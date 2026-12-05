"""Unit tests for ArUco perspective rectification, physical area accuracy (<2% error), and A4 mat generator."""

from __future__ import annotations

import base64
import math
from pathlib import Path

import cv2
import numpy as np

from app.calibration.homography import ArucoMatSpec, TrayHomographyCalibrator
from app.main import VisionServiceContainer
from app.schemas import AnalyzeRequest
from scripts.generate_aruco_mat import build_aruco_mat_image, save_aruco_mat


def _make_tilted_tray_scene(dpi: int = 120):
    """
    Build an A4 ArUco mat image, draw two synthetic dishes with known physical cm^2 areas,
    and warp the entire scene with an oblique perspective transform simulating a tilted camera.
    """
    span_w_cm = 24.0
    span_h_cm = 16.0
    mat = build_aruco_mat_image(
        dpi=dpi,
        span_width_cm=span_w_cm,
        span_height_cm=span_h_cm,
        marker_size_cm=3.0,
    )
    h, w = mat.shape[:2]
    px_per_cm = dpi / 2.54

    # Draw Dish 1 (pure blue rectangle): 8.0 cm x 5.0 cm = 40.0 cm^2 inside the center region
    cx, cy = w / 2.0, h / 2.0
    rect_w_cm, rect_h_cm = 8.0, 5.0
    gt_rect_cm2 = rect_w_cm * rect_h_cm
    rx0 = int(round(cx - 7.5 * px_per_cm))
    ry0 = int(round(cy - 2.5 * px_per_cm))
    rx1 = int(round(rx0 + rect_w_cm * px_per_cm))
    ry1 = int(round(ry0 + rect_h_cm * px_per_cm))
    cv2.rectangle(mat, (rx0, ry0), (rx1, ry1), (220, 40, 30), -1)  # BGR blue

    # Draw Dish 2 (pure green circle): radius 3.2 cm -> pi * 3.2^2 = 32.1699 cm^2
    radius_cm = 3.2
    gt_circle_cm2 = math.pi * (radius_cm ** 2)
    circ_center = (int(round(cx + 5.0 * px_per_cm)), int(round(cy + 0.5 * px_per_cm)))
    cv2.circle(mat, circ_center, int(round(radius_cm * px_per_cm)), (30, 200, 40), -1)  # BGR green

    # Apply a strong synthetic oblique perspective projection onto a larger dark tabletop canvas
    out_w, out_h = int(w * 1.25), int(h * 1.25)
    src_quad = np.array([[0, 0], [w - 1, 0], [w - 1, h - 1], [0, h - 1]], dtype=np.float32)
    dst_quad = np.array(
        [
            [out_w * 0.16, out_h * 0.10],  # tilted top-left inward
            [out_w * 0.88, out_h * 0.16],  # slight roll + keystone
            [out_w * 0.94, out_h * 0.90],  # closer bottom-right
            [out_w * 0.08, out_h * 0.84],  # closer bottom-left
        ],
        dtype=np.float32,
    )
    M = cv2.getPerspectiveTransform(src_quad, dst_quad)
    tilted = cv2.warpPerspective(
        mat,
        M,
        (out_w, out_h),
        flags=cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=(45, 45, 45),
    )
    return tilted, gt_rect_cm2, gt_circle_cm2


def test_homography_physical_area_error_under_2_percent():
    tilted_bgr, gt_rect_cm2, gt_circle_cm2 = _make_tilted_tray_scene(dpi=150)

    calibrator = TrayHomographyCalibrator(
        ArucoMatSpec(span_width_cm=24.0, span_height_cm=16.0, px_per_cm=30.0)
    )
    res = calibrator.rectify_array(tilted_bgr)

    assert res.rectified is True
    assert res.image_bgr is not None
    assert res.image_bgr.shape == (480, 720, 3)
    assert res.rectified_area_cm2 == 384.0
    assert set(res.detected_marker_ids) == {0, 1, 2, 3}

    # Segment the blue rectangle and green circle in the rectified bird's-eye image
    b, g, r = cv2.split(res.image_bgr)
    blue_mask = (b > 150) & (g < 100) & (r < 100)
    green_mask = (g > 140) & (b < 100) & (r < 100)

    est_rect_cm2 = calibrator.mask_area_cm2(blue_mask)
    est_circle_cm2 = calibrator.mask_area_cm2(green_mask)

    rect_rel_err = abs(est_rect_cm2 - gt_rect_cm2) / gt_rect_cm2
    circle_rel_err = abs(est_circle_cm2 - gt_circle_cm2) / gt_circle_cm2

    assert rect_rel_err < 0.02, f"Rectangle area error too high: {rect_rel_err:.4%} (est={est_rect_cm2}, gt={gt_rect_cm2})"
    assert circle_rel_err < 0.02, f"Circle area error too high: {circle_rel_err:.4%} (est={est_circle_cm2}, gt={gt_circle_cm2})"


def test_homography_graceful_fallback_without_markers():
    blank_tray = np.full((480, 640, 3), 210, dtype=np.uint8)
    ok, buf = cv2.imencode(".jpg", blank_tray)
    assert ok
    raw_bytes = buf.tobytes()

    calibrator = TrayHomographyCalibrator()
    res = calibrator.rectify_bytes(raw_bytes)

    assert res.rectified is False
    assert res.image_bytes == raw_bytes
    assert res.rectified_area_cm2 is None
    assert res.detected_marker_ids == []


def test_generate_aruco_mat_saves_png_and_pdf(tmp_path: Path):
    out_png = tmp_path / "mat_a4.png"
    png_path, pdf_path = save_aruco_mat(out_png, dpi=100, also_pdf=True)

    assert png_path.exists() and png_path.stat().st_size > 1000
    assert pdf_path is not None and pdf_path.exists() and pdf_path.stat().st_size > 1000

    # Verify the saved PNG is directly detectable by TrayHomographyCalibrator
    loaded = cv2.imread(str(png_path))
    calibrator = TrayHomographyCalibrator()
    res = calibrator.rectify_array(loaded)
    assert res.rectified is True
    assert set(res.detected_marker_ids) == {0, 1, 2, 3}


def test_vision_service_populates_area_cm2_when_aruco_detected(tmp_path: Path):
    tilted_bgr, _, _ = _make_tilted_tray_scene(dpi=120)
    ok, buf = cv2.imencode(".jpg", tilted_bgr)
    assert ok
    img_b64 = base64.b64encode(buf.tobytes()).decode("utf-8")

    container = VisionServiceContainer()
    container.calibration.state_store_path = tmp_path / "tray_sessions.json"
    container.calibration._sessions = {}
    container.ablation_log_csv = tmp_path / "ablation.csv"

    before = container.analyze(
        AnalyzeRequest(tray_id="T_ARUCO_01", mode="before", user_id="u1", image_base64=img_b64)
    )
    assert before.homography_calibrated is True
    assert all(d.area_cm2 is not None and d.area_cm2 > 0 for d in before.dishes)

    after = container.analyze(
        AnalyzeRequest(tray_id="T_ARUCO_01", mode="after", user_id="u1", image_base64=img_b64)
    )
    assert after.homography_calibrated is True
    assert all(d.area_cm2 is not None and d.area_cm2 > 0 for d in after.dishes)
    assert 0.20 <= after.overall_leftover_ratio <= 0.35

    # Without ArUco markers, homography_calibrated falls back to False and area_cm2 is None
    plain = np.full((240, 320, 3), 180, dtype=np.uint8)
    ok2, buf2 = cv2.imencode(".jpg", plain)
    assert ok2
    plain_b64 = base64.b64encode(buf2.tobytes()).decode("utf-8")
    fallback_resp = container.analyze(
        AnalyzeRequest(tray_id="T_NO_ARUCO_01", mode="before", user_id="u1", image_base64=plain_b64)
    )
    assert fallback_resp.homography_calibrated is False
    assert all(d.area_cm2 is None for d in fallback_resp.dishes)
