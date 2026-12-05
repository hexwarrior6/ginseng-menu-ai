#!/bin/bash
# NTU EEE Cluster 02 — Step 1: Free CPU-only job (0 SU)
# Installs Python dependencies into SSD Conda env + downloads & converts FoodSeg103 -> YOLO-Seg.
#
# Usage (from login node, NEVER run installs/downloads directly on login node):
#   export P=/projects/<your_ssd_project>
#   sbatch --export=ALL,P=$P training/slurm_01_prepare_data.sh

#SBATCH --job-name=cp-prep-data
#SBATCH --cpus-per-task=8
#SBATCH --time=02:00:00
#SBATCH --output=%x-%j.out

set -euo pipefail

: "${P:?Please set P=/projects/<your_ssd_project> (created via storagemgr on SSD tier)}"
REPO_DIR="${REPO_DIR:-$SLURM_SUBMIT_DIR}"
ENV_PREFIX="$P/conda_envs/canteenpulse"
DATASET_DIR="$P/data/canteen_seg_dataset"

# Required cache & scratch redirection (keep $HOME and /tmp clean)
export TMPDIR="$P/.tmp/$SLURM_JOB_ID"
export PIP_CACHE_DIR="$P/.tmp/pip"
export CONDA_PKGS_DIRS="$P/.tmp/conda"
export HF_HOME="$P/.tmp/hf"
export TRITON_CACHE_DIR="$P/.tmp/triton"
export XDG_CACHE_HOME="$P/.tmp/cache"
export YOLO_CONFIG_DIR="$P/.tmp/ultralytics"
mkdir -p "$TMPDIR" "$PIP_CACHE_DIR" "$CONDA_PKGS_DIRS" "$HF_HOME" "$XDG_CACHE_HOME" "$YOLO_CONFIG_DIR" "$P/models" "$P/runs"
trap 'rm -rf "$TMPDIR"' EXIT

module load Miniforge3

if [ ! -d "$ENV_PREFIX" ]; then
  echo "=== Creating Conda env on SSD: $ENV_PREFIX ==="
  conda create -y -p "$ENV_PREFIX" python=3.11
fi
source activate "$ENV_PREFIX"

echo "=== Installing training dependencies ==="
pip install -r "$REPO_DIR/training/requirements_train.txt"

echo "=== Downloading & converting FoodSeg103 -> $DATASET_DIR ==="
cd "$REPO_DIR"
python training/prepare_foodseg103.py \
  --mapping training/datasets.yaml \
  --out "$DATASET_DIR"

# Generate cluster-specific YOLO dataset YAML pointing to SSD storage
cat > "$P/dataset_yolo_seg.yaml" <<EOF
path: $DATASET_DIR
train: images/train
val: images/val

names:
  0: steamed_rice
  1: braised_pork
  2: fried_chicken
  3: tomato_scrambled_egg
  4: stir_fried_greens
  5: braised_tofu
  6: curry_chicken
  7: fried_noodles
EOF

echo "=== Step 1 complete! Dataset YAML: $P/dataset_yolo_seg.yaml ==="
