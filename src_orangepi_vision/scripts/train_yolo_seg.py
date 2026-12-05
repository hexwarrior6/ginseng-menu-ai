#!/usr/bin/env python3
"""
Cluster-ready YOLO-Seg training & fine-tuning script for CanteenPulse.

Recommended execution on university Linux GPU cluster:
    python scripts/train_yolo_seg.py \
        --data config/dataset_yolo_seg.yaml \
        --model yolo11n-seg.pt \
        --epochs 80 \
        --imgsz 640 \
        --batch 16 \
        --device 0 \
        --out-weight models/canteen_seg_v0.pt
"""

from __future__ import annotations

import argparse
import shutil
from pathlib import Path


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Train or fine-tune YOLO-Seg for CanteenPulse.")
    parser.add_argument(
        "--data",
        type=Path,
        default=Path("config/dataset_yolo_seg.yaml"),
        help="Path to Ultralytics YOLO dataset YAML.",
    )
    parser.add_argument(
        "--model",
        type=str,
        default="yolo11n-seg.pt",
        help="Base checkpoint (e.g. yolo11n-seg.pt, yolov8n-seg.pt, or previous models/canteen_seg_v0.pt).",
    )
    parser.add_argument("--epochs", type=int, default=80, help="Number of training epochs.")
    parser.add_argument("--imgsz", type=int, default=640, help="Input image size (640 recommended for RK3588S).")
    parser.add_argument("--batch", type=int, default=16, help="Batch size (-1 for auto).")
    parser.add_argument("--device", type=str, default="0", help="CUDA device id (e.g. '0'), 'mps', or 'cpu'.")
    parser.add_argument("--workers", type=int, default=8, help="Dataloader workers.")
    parser.add_argument("--project", type=str, default="data/runs/segment", help="Ultralytics run output dir.")
    parser.add_argument("--name", type=str, default="canteen_seg_v0", help="Run name.")
    parser.add_argument(
        "--out-weight",
        type=Path,
        default=Path("models/canteen_seg_v0.pt"),
        help="Destination path to copy best.pt after training.",
    )
    parser.add_argument("--resume", action="store_true", help="Resume interrupted training run.")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    from ultralytics import YOLO

    model = YOLO(args.model)
    results = model.train(
        data=str(args.data),
        epochs=args.epochs,
        imgsz=args.imgsz,
        batch=args.batch,
        device=args.device,
        workers=args.workers,
        project=args.project,
        name=args.name,
        resume=args.resume,
        patience=25,
        cos_lr=True,
        hsv_h=0.015,
        hsv_s=0.5,
        hsv_v=0.4,
        degrees=15.0,   # Top-down tray rotation invariance
        fliplr=0.5,
        flipud=0.5,
        mosaic=0.8,
    )

    save_dir = Path(results.save_dir)
    best_pt = save_dir / "weights" / "best.pt"
    if best_pt.exists():
        args.out_weight.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(best_pt, args.out_weight)
        print(f"Copied best checkpoint to: {args.out_weight}")
    else:
        print(f"Warning: best.pt not found under {save_dir / 'weights'}")


if __name__ == "__main__":
    main()
