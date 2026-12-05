# CanteenPulse Training Workspace (`training/`) — NTU EEE Cluster 02 Guide

This folder stores **reproducible dataset manifests and Slurm batch scripts** tailored strictly to **[NTU EEE Cluster 02 (`NTUEEECluster/docs`)](https://github.com/NTUEEECluster/docs)**.

## Critical Cluster Rules (Already Enforced in Our Scripts)
1. **Never run installs, downloads, or training on the login node** (3 CPU / 16 GB cap; exceeding it kills all your login processes).
2. **All environments, datasets, caches, and runs MUST go on an SSD project directory** (`/projects/<name>` where `readlink -f` resolves to `/projects/_ssd/...`), NOT `$HOME` (50 GB) or `/tmp` (4 GB).
3. **GPU jobs MUST name one exact GPU model** (`--gres=gpu:a40:1`, 180 SU/GPU-hr) and **MUST NOT set `--cpus-per-task` or `--mem`** (4 CPUs + fixed RAM come automatically per GPU).
4. **CPU-only jobs cost 0 SU** — so dataset prep (`slurm_01`) and model export (`slurm_03`) run as free CPU batch jobs!

---

## Step-by-Step SOP on NTU EEE Cluster 02

### 0. One-Time Setup on Login Node (Editing & Storage Only)
```bash
# 1) Create an SSD project directory (e.g. canteenpulse)
storagemgr
# Verify it is on SSD:
export P=/projects/canteenpulse
readlink -f "$P"   # Must start with /projects/_ssd/

# 2) Redirect caches permanently in ~/.bashrc (required by cluster rules)
cat <<'EOF' >> ~/.bashrc
export P=/projects/canteenpulse
export TMPDIR=$P/.tmp
export PIP_CACHE_DIR=$P/.tmp/pip CONDA_PKGS_DIRS=$P/.tmp/conda
export HF_HOME=$P/.tmp/hf TRITON_CACHE_DIR=$P/.tmp/triton XDG_CACHE_HOME=$P/.tmp/cache
mkdir -p $TMPDIR
EOF
source ~/.bashrc

# 3) Clone code into $HOME (lightweight code/configs only)
cd ~
git clone -b feat/canteenpulse-vision https://github.com/hexwarrior6/ginseng-menu-ai.git
cd ~/ginseng-menu-ai/src_orangepi_vision

# 4) Check live GPU availability & your QoS before submitting
sinfo
sacctmgr show assoc user=$USER format=Account,QOS%40,DefaultQOS
```

### 1. Submit the 3-Stage Pipeline via `sbatch`
```bash
cd ~/ginseng-menu-ai/src_orangepi_vision

# Stage 1 (Free CPU job, 0 SU): create Conda env on SSD + download & convert FoodSeg103
JOB1=$(sbatch --parsable --export=ALL,P=$P training/slurm_01_prepare_data.sh)
echo "Stage 1 Job ID: $JOB1"

# Stage 2 (GPU job: 1x A40, auto-starts after Stage 1 succeeds)
JOB2=$(sbatch --parsable --dependency=afterok:$JOB1 --export=ALL,P=$P training/slurm_02_train_gpu.sh)
echo "Stage 2 Job ID: $JOB2"

# Stage 3 (Free CPU job, 0 SU, auto-starts after Stage 2 succeeds): export ONNX
JOB3=$(sbatch --parsable --dependency=afterok:$JOB2 --export=ALL,P=$P training/slurm_03_export_cpu.sh)
echo "Stage 3 Job ID: $JOB3"

# Monitor jobs
squeue --me
```

> If `a40` nodes are busy when you check `sinfo`, override the GPU model at submission time, e.g.:
> `sbatch --gres=gpu:l40:1 --export=ALL,P=$P training/slurm_02_train_gpu.sh`

### 2. Fine-Tuning v1 on Real Top-Down Tray Photos (After Hardware Arrives)
1. Upload your 30–50 annotated Roboflow YOLO-Seg images to `$P/data/canteen_seg_v1/`.
2. Submit a short GPU fine-tune job starting from `v0`:
   ```bash
   sbatch --export=ALL,P=$P,DATA_YAML=$P/data/canteen_seg_v1/data.yaml,MODEL_BASE=$P/models/canteen_seg_v0.pt,EPOCHS=40,BATCH=8,OUT_NAME=canteen_seg_v1 \
     training/slurm_02_train_gpu.sh
   ```

---

## Curated Open-Source Datasets
| Dataset | Source | Scale | Best Use |
| :--- | :--- | :---: | :--- |
| **FoodSeg103** | Hugging Face `EduardoPacheco/FoodSeg103` | 7,118 imgs, 103 classes | **v0 baseline** (automated by `slurm_01_prepare_data.sh`) |
| **UEC-FoodPix Complete** | http://mm.cs.uec.ac.jp/uecfoodpix/ | 10,000 Asian meal imgs | Optional Asian dish expansion |
| **Roboflow Universe** | Search `canteen tray` / `food waste` (Instance Segmentation) | Varies | **v1 real-tray fine-tuning** |
