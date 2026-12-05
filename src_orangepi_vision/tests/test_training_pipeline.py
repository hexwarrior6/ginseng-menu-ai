"""Unit tests for FoodSeg103 -> YOLO-Seg polygon conversion logic."""

from __future__ import annotations

from pathlib import Path

import numpy as np

from training.prepare_foodseg103 import format_yolo_seg_lines, load_mapping, mask_to_yolo_polygons


def test_datasets_yaml_mapping_loads():
    mapping_path = Path(__file__).resolve().parent.parent / "training" / "datasets.yaml"
    repo_id, splits, src_to_target = load_mapping(mapping_path)
    assert repo_id == "EduardoPacheco/FoodSeg103"
    assert "train" in splits and "val" in splits
    assert src_to_target[66] == 0  # rice -> steamed_rice
    assert src_to_target[47] == 1  # pork -> braised_pork
    assert src_to_target[68] == 5  # tofu -> braised_tofu


def test_mask_to_yolo_polygons_produces_normalized_coords():
    mask = np.zeros((200, 200), dtype=np.uint8)
    mask[20:100, 20:100] = 66  # rice rectangle (16% area)
    mask[120:180, 120:180] = 47  # pork rectangle (9% area)
    mask[0:2, 0:2] = 68  # tiny noise (< min_area_ratio), should be filtered out

    polys = mask_to_yolo_polygons(mask, {66: 0, 47: 1, 68: 5}, min_area_ratio=0.004)
    classes = [cls_id for cls_id, _ in polys]
    assert classes == [0, 1]

    text = format_yolo_seg_lines(polys)
    lines = [ln for ln in text.strip().splitlines() if ln]
    assert len(lines) == 2
    for ln in lines:
        parts = ln.split()
        assert int(parts[0]) in (0, 1)
        coords = [float(x) for x in parts[1:]]
        assert len(coords) >= 6 and len(coords) % 2 == 0
        assert all(0.0 <= c <= 1.0 for c in coords)
