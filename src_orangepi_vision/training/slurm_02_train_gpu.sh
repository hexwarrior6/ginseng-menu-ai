#!/bin/bash
# NTU EEE Cluster 02 — Step 2: GPU batch training job
# Rules obeyed:
#   - Named single GPU model: --gres=gpu:a40:1 (180 SU/GPU-hr, cheapest tier; check `sinfo`)
#   - NO --cpus-per-task and NO --mem (4 CPUs + fixed RAM allocated automatically per GPU)
#   - All caches, temp files, runs, and weights live on SSD project dir $P
#
# Usage:
#   export P=/projects/<your_ssd_project>
#   sbatch --export=ALL,P=$P training/slurm_02_train_gpu.sh
#
# Optional overrides via --export:
#   MODEL_BASE=yolo11n-seg.pt EPOCHS=80 BATCH=16 OUT_NAME=canteen_seg_v0

#SBATCH --job-name=cp-yolo-train
#SBATCH --gres=gpu:a40:1
#SBATCH --time=02:00:00
#SBATCH --output=%x-%j.out

set -euo pipefail

: "${P:?Please set P=/projects/<your_ssd_project> (SSD tier)}"
REPO_DIR="${REPO_DIR:-$SLURM_SUBMIT_DIR}"
ENV_PREFIX="$P/conda_envs/canteenpulse"
DATA_YAML="${DATA_YAML:-$P/dataset_yolo_seg.yaml}"
MODEL_BASE="${MODEL_BASE:-yolo11n-seg.pt}"
EPOCHS="${EPOCHS:-80}"
BATCH="${BATCH:-16}"
OUT_NAME="${OUT_NAME:-canteen_seg_v0}"
OUT_WEIGHT="$P/models/${OUT_NAME}.pt"

export TMPDIR="$P/.tmp/$SLURM_JOB_ID"
export PIP_CACHE_DIR="$P/.tmp/pip"
export CONDA_PKGS_DIRS="$P/.tmp/conda"
export HF_HOME="$P/.tmp/hf"
export TRITON_CACHE_DIR="$P/.tmp/triton"
export XDG_CACHE_HOME="$P/.tmp/cache"
export YOLO_CONFIG_DIR="$P/.tmp/ultralytics"
mkdir -p "$TMPDIR" "$P/models" "$P/runs"
trap 'rm -rf "$TMPDIR"' EXIT

module load Miniforge3
source activate "$ENV_PREFIX"

cd "$REPO_DIR"
echo "=== Training YOLO-Seg on GPU (data=$DATA_YAML, model=$MODEL_BASE, epochs=$EPOCHS) ==="
python scripts/train_yolo_seg.py \
  --data "$DATA_YAML" \
  --model "$MODEL_BASE" \
  --epochs "$EPOCHS" \
  --imgsz 640 \
  --batch "$BATCH" \
  --device 0 \
  --workers 4 \
  --project "$P/runs/segment" \
  --name "$OUT_NAME" \
  --out-weight "$OUT_WEIGHT"

echo "=== Training finished! Best checkpoint saved to: $OUT_WEIGHT ==="
