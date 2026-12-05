#!/bin/bash
# NTU EEE Cluster 02 — Step 3: Free CPU-only export job (0 SU)
# Exports trained .pt -> .onnx (and optional RK3588S .rknn if TO_RKNN=1 and rknn-toolkit2 is installed).
#
# Usage:
#   export P=/projects/<your_ssd_project>
#   sbatch --export=ALL,P=$P training/slurm_03_export_cpu.sh

#SBATCH --job-name=cp-yolo-export
#SBATCH --cpus-per-task=4
#SBATCH --time=00:45:00
#SBATCH --output=%x-%j.out

set -euo pipefail

: "${P:?Please set P=/projects/<your_ssd_project> (SSD tier)}"
REPO_DIR="${REPO_DIR:-$SLURM_SUBMIT_DIR}"
ENV_PREFIX="$P/conda_envs/canteenpulse"
WEIGHTS="${WEIGHTS:-$P/models/canteen_seg_v0.pt}"
TO_RKNN="${TO_RKNN:-0}"

export TMPDIR="$P/.tmp/$SLURM_JOB_ID"
export XDG_CACHE_HOME="$P/.tmp/cache"
export YOLO_CONFIG_DIR="$P/.tmp/ultralytics"
mkdir -p "$TMPDIR"
trap 'rm -rf "$TMPDIR"' EXIT

module load Miniforge3
source activate "$ENV_PREFIX"

cd "$REPO_DIR"
echo "=== Exporting $WEIGHTS ==="
if [ "$TO_RKNN" = "1" ]; then
  python scripts/export_model.py --weights "$WEIGHTS" --imgsz 640 --to-rknn
else
  python scripts/export_model.py --weights "$WEIGHTS" --imgsz 640
fi

echo "=== Export complete! Check $P/models/ ==="
