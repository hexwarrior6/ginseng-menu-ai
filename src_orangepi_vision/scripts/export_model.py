#!/usr/bin/env python3
"""
Export trained YOLO-Seg checkpoint: `.pt` -> `.onnx` -> `.rknn` (RK3588S NPU).

Note:
- `.pt` -> `.onnx` works on any machine with `ultralytics` + `onnx`.
- `.onnx` -> `.rknn` requires Rockchip `rknn-toolkit2` on Linux x86_64 (e.g., university cluster).

Usage:
    # Step 1: Export ONNX
    python scripts/export_model.py --weights models/canteen_seg_v0.pt --imgsz 640

    # Step 2 (Linux x86_64 with rknn-toolkit2): Convert ONNX to RK3588S RKNN
    python scripts/export_model.py \
        --weights models/canteen_seg_v0.pt \
        --imgsz 640 \
        --to-rknn \
        --quant-dataset data/rknn_quant_list.txt
"""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Optional


def export_onnx(weights: Path, imgsz: int, opset: int = 12) -> Path:
    from ultralytics import YOLO

    model = YOLO(str(weights))
    # opset=12 and simplify=True are recommended for Rockchip RKNN compatibility
    exported = model.export(format="onnx", imgsz=imgsz, opset=opset, simplify=True, dynamic=False)
    onnx_path = Path(exported)
    print(f"ONNX exported: {onnx_path}")
    return onnx_path


def convert_onnx_to_rknn(
    onnx_path: Path,
    rknn_path: Path,
    *,
    target_platform: str = "rk3588",
    quant_dataset: Optional[Path] = None,
) -> Path:
    try:
        from rknn.api import RKNN
    except ImportError as exc:
        raise RuntimeError(
            "rknn-toolkit2 is not installed. Run `--to-rknn` on a Linux x86_64 machine "
            "(such as the university cluster) with rknn-toolkit2 installed."
        ) from exc

    do_quant = quant_dataset is not None and quant_dataset.exists()
    rknn = RKNN(verbose=False)
    try:
        rknn.config(
            mean_values=[[0, 0, 0]],
            std_values=[[255, 255, 255]],
            target_platform=target_platform,
        )
        ret = rknn.load_onnx(model=str(onnx_path))
        if ret != 0:
            raise RuntimeError(f"RKNN load_onnx failed (code={ret})")

        ret = rknn.build(
            do_quantization=do_quant,
            dataset=str(quant_dataset) if do_quant else None,
        )
        if ret != 0:
            raise RuntimeError(f"RKNN build failed (code={ret})")

        rknn_path.parent.mkdir(parents=True, exist_ok=True)
        ret = rknn.export_rknn(str(rknn_path))
        if ret != 0:
            raise RuntimeError(f"RKNN export_rknn failed (code={ret})")

        print(f"RKNN exported ({target_platform}, quant={do_quant}): {rknn_path}")
        return rknn_path
    finally:
        rknn.release()


def main() -> None:
    parser = argparse.ArgumentParser(description="Export YOLO-Seg .pt to .onnx and optional RK3588S .rknn.")
    parser.add_argument("--weights", required=True, type=Path, help="Path to .pt or existing .onnx file.")
    parser.add_argument("--imgsz", type=int, default=640, help="Static export resolution.")
    parser.add_argument("--opset", type=int, default=12, help="ONNX opset version (12 recommended for RKNN).")
    parser.add_argument("--to-rknn", action="store_true", help="Also convert ONNX to RK3588S .rknn.")
    parser.add_argument("--platform", type=str, default="rk3588", help="Rockchip target platform.")
    parser.add_argument(
        "--quant-dataset",
        type=Path,
        default=None,
        help="Optional text file listing calibration image paths for INT8 quantization.",
    )
    args = parser.parse_args()

    if args.weights.suffix.lower() == ".onnx":
        onnx_path = args.weights
    else:
        onnx_path = export_onnx(args.weights, imgsz=args.imgsz, opset=args.opset)

    if args.to_rknn:
        rknn_path = onnx_path.with_suffix(".rknn")
        convert_onnx_to_rknn(
            onnx_path,
            rknn_path,
            target_platform=args.platform,
            quant_dataset=args.quant_dataset,
        )


if __name__ == "__main__":
    main()
