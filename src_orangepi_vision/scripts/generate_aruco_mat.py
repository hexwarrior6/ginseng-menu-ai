"""Generate a printable A4 landscape ArUco calibration mat for CanteenPulse tray homography.

Usage:
    python scripts/generate_aruco_mat.py --output data/canteenpulse_aruco_mat_a4.png --pdf
"""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Tuple

import cv2
import numpy as np
from PIL import Image

# Standard A4 landscape physical size in cm
A4_WIDTH_CM = 29.7
A4_HEIGHT_CM = 21.0


def _generate_aruco_marker_img(dictionary: any, marker_id: int, side_px: int) -> np.ndarray:
    if hasattr(cv2.aruco, "generateImageMarker"):
        return cv2.aruco.generateImageMarker(dictionary, marker_id, side_px)
    return cv2.aruco.drawMarker(dictionary, marker_id, side_px)


def build_aruco_mat_image(
    *,
    dpi: int = 300,
    dictionary_name: str = "DICT_4X4_50",
    corner_ids: Tuple[int, int, int, int] = (0, 1, 2, 3),
    span_width_cm: float = 24.0,
    span_height_cm: float = 16.0,
    marker_size_cm: float = 3.0,
) -> np.ndarray:
    """
    Render an A4 landscape calibration mat (BGR numpy array) with 4 corner ArUco markers.

    Marker center-to-center span matches `span_width_cm` x `span_height_cm` so printing
    at 100% scale yields exact physical area calibration via `TrayHomographyCalibrator`.
    """
    px_per_cm = dpi / 2.54
    canvas_w = int(round(A4_WIDTH_CM * px_per_cm))
    canvas_h = int(round(A4_HEIGHT_CM * px_per_cm))
    marker_px = max(32, int(round(marker_size_cm * px_per_cm)))

    if span_width_cm + marker_size_cm > A4_WIDTH_CM - 0.6:
        raise ValueError("span_width_cm + marker_size_cm exceeds printable A4 width.")
    if span_height_cm + marker_size_cm > A4_HEIGHT_CM - 0.6:
        raise ValueError("span_height_cm + marker_size_cm exceeds printable A4 height.")

    canvas = np.full((canvas_h, canvas_w, 3), 255, dtype=np.uint8)

    dict_id = getattr(cv2.aruco, dictionary_name)
    dictionary = (
        cv2.aruco.getPredefinedDictionary(dict_id)
        if hasattr(cv2.aruco, "getPredefinedDictionary")
        else cv2.aruco.Dictionary_get(dict_id)
    )

    cx_mid = canvas_w / 2.0
    cy_mid = canvas_h / 2.0
    half_w = (span_width_cm * px_per_cm) / 2.0
    half_h = (span_height_cm * px_per_cm) / 2.0

    # Corner centers in order: TL, TR, BR, BL
    centers = [
        (cx_mid - half_w, cy_mid - half_h),
        (cx_mid + half_w, cy_mid - half_h),
        (cx_mid + half_w, cy_mid + half_h),
        (cx_mid - half_w, cy_mid + half_h),
    ]
    labels = ["TL", "TR", "BR", "BL"]

    # Draw subtle light-gray tray alignment guide connecting marker centers
    tl_i = (int(round(centers[0][0])), int(round(centers[0][1])))
    br_i = (int(round(centers[2][0])), int(round(centers[2][1])))
    cv2.rectangle(canvas, tl_i, br_i, (215, 215, 215), max(1, dpi // 150))

    # Draw faint center crosshair for tray centering
    ch_len = int(round(0.6 * px_per_cm))
    cv2.line(
        canvas,
        (int(round(cx_mid)) - ch_len, int(round(cy_mid))),
        (int(round(cx_mid)) + ch_len, int(round(cy_mid))),
        (200, 200, 200),
        max(1, dpi // 150),
    )
    cv2.line(
        canvas,
        (int(round(cx_mid)), int(round(cy_mid)) - ch_len),
        (int(round(cx_mid)), int(round(cy_mid)) + ch_len),
        (200, 200, 200),
        max(1, dpi // 150),
    )

    # Paste 4 ArUco markers with clean white quiet zones
    quiet_pad = max(4, int(round(0.35 * px_per_cm)))
    for marker_id, (cx, cy), corner_lbl in zip(corner_ids, centers, labels):
        x0 = int(round(cx - marker_px / 2.0))
        y0 = int(round(cy - marker_px / 2.0))
        # Ensure white quiet zone around marker
        qx0 = max(0, x0 - quiet_pad)
        qy0 = max(0, y0 - quiet_pad)
        qx1 = min(canvas_w, x0 + marker_px + quiet_pad)
        qy1 = min(canvas_h, y0 + marker_px + quiet_pad)
        canvas[qy0:qy1, qx0:qx1] = 255

        marker_gray = _generate_aruco_marker_img(dictionary, marker_id, marker_px)
        marker_bgr = cv2.cvtColor(marker_gray, cv2.COLOR_GRAY2BGR)
        canvas[y0 : y0 + marker_px, x0 : x0 + marker_px] = marker_bgr

        # Small corner annotation well outside quiet zone
        font_scale = max(0.35, dpi / 500.0)
        thickness = max(1, dpi // 200)
        text = f"ID {marker_id} ({corner_lbl})"
        tx = x0 if corner_lbl in ("TL", "BL") else max(0, x0)
        ty = (qy0 - max(6, dpi // 60)) if corner_lbl in ("TL", "TR") else min(canvas_h - 8, qy1 + max(18, dpi // 18))
        if ty > 12:
            cv2.putText(
                canvas,
                text,
                (tx, ty),
                cv2.FONT_HERSHEY_SIMPLEX,
                font_scale,
                (90, 90, 90),
                thickness,
                cv2.LINE_AA,
            )

    # Footer specification and 5 cm print-scale verification bar
    footer_y = canvas_h - int(round(0.55 * px_per_cm))
    font_scale = max(0.4, dpi / 460.0)
    thickness = max(1, dpi // 180)
    area_cm2 = span_width_cm * span_height_cm
    footer_text = (
        f"CanteenPulse A4 Calibration Mat | {dictionary_name} | "
        f"Span: {span_width_cm:.1f} x {span_height_cm:.1f} cm ({area_cm2:.1f} cm^2) | "
        f"Print 100% Actual Size"
    )
    cv2.putText(
        canvas,
        footer_text,
        (int(round(1.5 * px_per_cm)), footer_y),
        cv2.FONT_HERSHEY_SIMPLEX,
        font_scale,
        (70, 70, 70),
        thickness,
        cv2.LINE_AA,
    )

    # 5 cm scale verification ruler at top center
    bar_len_px = int(round(5.0 * px_per_cm))
    bar_x0 = int(round(cx_mid - bar_len_px / 2.0))
    bar_y = int(round(0.85 * px_per_cm))
    tick_h = max(4, int(round(0.18 * px_per_cm)))
    cv2.line(canvas, (bar_x0, bar_y), (bar_x0 + bar_len_px, bar_y), (60, 60, 60), max(1, dpi // 150))
    for cm_tick in range(6):
        tx = bar_x0 + int(round(cm_tick * px_per_cm))
        cv2.line(canvas, (tx, bar_y - tick_h), (tx, bar_y + tick_h), (60, 60, 60), max(1, dpi // 150))
    cv2.putText(
        canvas,
        "5.0 cm scale check",
        (bar_x0 + bar_len_px + int(round(0.3 * px_per_cm)), bar_y + tick_h // 2),
        cv2.FONT_HERSHEY_SIMPLEX,
        max(0.35, dpi / 520.0),
        (80, 80, 80),
        max(1, dpi // 200),
        cv2.LINE_AA,
    )

    return canvas


def save_aruco_mat(
    output_png: Path,
    *,
    dpi: int = 300,
    also_pdf: bool = False,
    dictionary_name: str = "DICT_4X4_50",
    corner_ids: Tuple[int, int, int, int] = (0, 1, 2, 3),
    span_width_cm: float = 24.0,
    span_height_cm: float = 16.0,
    marker_size_cm: float = 3.0,
) -> Tuple[Path, Path | None]:
    """Generate and save the A4 calibration mat as PNG (with DPI metadata) and optional PDF."""
    img_bgr = build_aruco_mat_image(
        dpi=dpi,
        dictionary_name=dictionary_name,
        corner_ids=corner_ids,
        span_width_cm=span_width_cm,
        span_height_cm=span_height_cm,
        marker_size_cm=marker_size_cm,
    )
    output_png.parent.mkdir(parents=True, exist_ok=True)
    img_rgb = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2RGB)
    pil_img = Image.fromarray(img_rgb)
    pil_img.save(output_png, format="PNG", dpi=(dpi, dpi))

    pdf_path: Path | None = None
    if also_pdf:
        pdf_path = output_png.with_suffix(".pdf")
        pil_img.save(pdf_path, format="PDF", resolution=float(dpi))

    return output_png, pdf_path


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate printable A4 ArUco calibration mat for CanteenPulse.")
    parser.add_argument(
        "--output",
        type=Path,
        default=Path(__file__).resolve().parent.parent / "data" / "canteenpulse_aruco_mat_a4.png",
        help="Output PNG path (default: data/canteenpulse_aruco_mat_a4.png)",
    )
    parser.add_argument("--dpi", type=int, default=300, help="Print resolution in DPI (default: 300)")
    parser.add_argument("--pdf", action="store_true", help="Also export a matching A4 PDF alongside PNG")
    parser.add_argument("--span-width-cm", type=float, default=24.0, help="Horizontal marker center span in cm")
    parser.add_argument("--span-height-cm", type=float, default=16.0, help="Vertical marker center span in cm")
    parser.add_argument("--marker-size-cm", type=float, default=3.0, help="Marker side length in cm")
    args = parser.parse_args()

    png_path, pdf_path = save_aruco_mat(
        args.output,
        dpi=args.dpi,
        also_pdf=args.pdf,
        span_width_cm=args.span_width_cm,
        span_height_cm=args.span_height_cm,
        marker_size_cm=args.marker_size_cm,
    )
    print(f"Saved A4 ArUco calibration mat PNG: {png_path} ({args.dpi} DPI)")
    if pdf_path:
        print(f"Saved A4 ArUco calibration mat PDF: {pdf_path}")


if __name__ == "__main__":
    main()
