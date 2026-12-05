#!/usr/bin/env python3
"""
Download EduardoPacheco/FoodSeg103 from Hugging Face and convert pixel masks
into Ultralytics YOLO-Seg polygon labels for CanteenPulse v0 pretraining.

Usage (from src_orangepi_vision/):
    python training/prepare_foodseg103.py \
        --mapping training/datasets.yaml \
        --out data/canteen_seg_dataset
"""

from __future__ import annotations

import argparse
from collections import Counter
from pathlib import Path
from typing import Dict, List, Tuple

import cv2
import numpy as np
import yaml


def mask_to_yolo_polygons(
    mask: np.ndarray,
    src_to_target: Dict[int, int],
    *,
    min_area_ratio: float = 0.004,
    epsilon_ratio: float = 0.003,
) -> List[Tuple[int, List[float]]]:
    """
    Convert a 2D integer semantic mask (H, W) into YOLO-Seg normalized polygon rows.

    Returns a list of (target_class_id, [x1, y1, x2, y2, ...]) tuples.
    """
    h, w = mask.shape[:2]
    total_area = float(max(h * w, 1))
    min_pixels = total_area * min_area_ratio

    # Group source pixel IDs that map to the same CanteenPulse target class
    target_to_src: Dict[int, List[int]] = {}
    for src_id, tgt_id in src_to_target.items():
        target_to_src.setdefault(tgt_id, []).append(src_id)

    polygons: List[Tuple[int, List[float]]] = []
    present_vals = set(np.unique(mask).tolist())

    for tgt_id, src_ids in sorted(target_to_src.items()):
        matched = [sid for sid in src_ids if sid in present_vals]
        if not matched:
            continue

        binary = np.isin(mask, matched).astype(np.uint8) * 255
        contours, _ = cv2.findContours(binary, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

        for cnt in contours:
            area = cv2.contourArea(cnt)
            if area < min_pixels:
                continue

            peri = cv2.arcLength(cnt, True)
            approx = cv2.approxPolyDP(cnt, epsilon_ratio * peri, True)
            pts = approx.reshape(-1, 2)
            if len(pts) < 3:
                continue

            coords: List[float] = []
            for x, y in pts:
                coords.append(round(min(max(float(x) / w, 0.0), 1.0), 6))
                coords.append(round(min(max(float(y) / h, 0.0), 1.0), 6))
            polygons.append((tgt_id, coords))

    return polygons


def format_yolo_seg_lines(polygons: List[Tuple[int, List[float]]]) -> str:
    lines = []
    for cls_id, coords in polygons:
        coord_str = " ".join(f"{v:.6f}" for v in coords)
        lines.append(f"{cls_id} {coord_str}")
    return "\n".join(lines) + ("\n" if lines else "")


def load_mapping(yaml_path: Path) -> Tuple[str, Dict[str, str], Dict[int, int]]:
    with open(yaml_path, "r", encoding="utf-8") as f:
        cfg = yaml.safe_load(f) or {}

    hf_cfg = cfg["sources"]["foodseg103"]
    repo_id = hf_cfg["repo_id"]
    splits = hf_cfg.get("splits", {"train": "train", "val": "validation"})

    raw_map = cfg.get("foodseg103_to_canteenpulse", {})
    src_to_target: Dict[int, int] = {}
    for target_cls, src_list in raw_map.items():
        for src_id in src_list:
            src_to_target[int(src_id)] = int(target_cls)

    return repo_id, splits, src_to_target


def convert_split(
    dataset,
    split_name: str,
    out_root: Path,
    src_to_target: Dict[int, int],
    *,
    max_samples: int = 0,
    min_area_ratio: float = 0.004,
) -> Tuple[int, Counter]:
    img_dir = out_root / "images" / split_name
    lbl_dir = out_root / "labels" / split_name
    img_dir.mkdir(parents=True, exist_ok=True)
    lbl_dir.mkdir(parents=True, exist_ok=True)

    kept = 0
    class_counts: Counter = Counter()

    for idx, sample in enumerate(dataset):
        if max_samples > 0 and kept >= max_samples:
            break

        mask_img = sample["label"]
        mask_arr = np.array(mask_img)
        if mask_arr.ndim == 3:
            mask_arr = mask_arr[:, :, 0]

        polygons = mask_to_yolo_polygons(
            mask_arr,
            src_to_target,
            min_area_ratio=min_area_ratio,
        )
        if not polygons:
            continue

        sample_id = sample.get("id", idx)
        stem = f"foodseg103_{split_name}_{sample_id}"
        img_out = img_dir / f"{stem}.jpg"
        lbl_out = lbl_dir / f"{stem}.txt"

        sample["image"].convert("RGB").save(img_out, format="JPEG", quality=92)
        lbl_out.write_text(format_yolo_seg_lines(polygons), encoding="utf-8")

        kept += 1
        for cls_id, _ in polygons:
            class_counts[cls_id] += 1

    return kept, class_counts


def main() -> None:
    parser = argparse.ArgumentParser(description="Download FoodSeg103 and convert to YOLO-Seg format.")
    parser.add_argument("--mapping", type=Path, default=Path("training/datasets.yaml"))
    parser.add_argument("--out", type=Path, default=Path("data/canteen_seg_dataset"))
    parser.add_argument("--max-train", type=int, default=0, help="Limit train images (0 = all matching).")
    parser.add_argument("--max-val", type=int, default=0, help="Limit val images (0 = all matching).")
    parser.add_argument("--min-area-ratio", type=float, default=0.004, help="Filter tiny noisy masks.")
    args = parser.parse_args()

    from datasets import load_dataset

    repo_id, splits, src_to_target = load_mapping(args.mapping)
    print(f"Loading Hugging Face dataset: {repo_id} ...")

    for yolo_split, hf_split in splits.items():
        ds = load_dataset(repo_id, split=hf_split)
        limit = args.max_train if yolo_split == "train" else args.max_val
        kept, counts = convert_split(
            ds,
            yolo_split,
            args.out,
            src_to_target,
            max_samples=limit,
            min_area_ratio=args.min_area_ratio,
        )
        print(f"[{yolo_split}] Kept {kept} images | instance counts by target class: {dict(sorted(counts.items()))}")

    print(f"Dataset ready at: {args.out.resolve()}")


if __name__ == "__main__":
    main()
