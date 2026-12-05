"""ArUco 4-corner perspective rectification (homography) and physical area (cm^2) calibration."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

logger = logging.getLogger("canteenpulse.vision.homography")


@dataclass
class ArucoMatSpec:
    """Physical geometry of the 4-corner ArUco tray calibration mat."""

    dictionary_name: str = "DICT_4X4_50"
    corner_ids: Tuple[int, int, int, int] = (0, 1, 2, 3)  # TL, TR, BR, BL
    span_width_cm: float = 24.0   # Horizontal center-to-center distance between corner markers
    span_height_cm: float = 16.0  # Vertical center-to-center distance between corner markers
    px_per_cm: float = 30.0       # Output bird's-eye resolution (pixels per cm)

    @property
    def rectified_width_px(self) -> int:
        return int(round(self.span_width_cm * self.px_per_cm))

    @property
    def rectified_height_px(self) -> int:
        return int(round(self.span_height_cm * self.px_per_cm))

    @property
    def rectified_area_cm2(self) -> float:
        return round(self.span_width_cm * self.span_height_cm, 4)

    @property
    def cm2_per_pixel(self) -> float:
        total_px = float(max(self.rectified_width_px * self.rectified_height_px, 1))
        return self.rectified_area_cm2 / total_px


@dataclass
class RectificationResult:
    """Result of attempting ArUco bird's-eye perspective rectification on a tray image."""

    rectified: bool
    image_bgr: Optional[np.ndarray] = None
    image_bytes: Optional[bytes] = None
    homography_matrix: Optional[np.ndarray] = None
    rectified_area_cm2: Optional[float] = None
    px_per_cm: Optional[float] = None
    detected_marker_ids: List[int] = field(default_factory=list)


def _get_aruco_dictionary(cv2_mod: Any, dictionary_name: str):
    if not hasattr(cv2_mod, "aruco"):
        raise RuntimeError("Installed OpenCV build does not include cv2.aruco.")
    dict_id = getattr(cv2_mod.aruco, dictionary_name, None)
    if dict_id is None:
        raise ValueError(f"Unsupported ArUco dictionary: {dictionary_name}")
    if hasattr(cv2_mod.aruco, "getPredefinedDictionary"):
        return cv2_mod.aruco.getPredefinedDictionary(dict_id)
    return cv2_mod.aruco.Dictionary_get(dict_id)


def _detect_aruco_markers(cv2_mod: Any, gray: np.ndarray, dictionary: Any):
    """Cross-version ArUco detection supporting OpenCV 4.7+/5.x and legacy 4.5-4.6."""
    if hasattr(cv2_mod.aruco, "ArucoDetector"):
        params = cv2_mod.aruco.DetectorParameters()
        if hasattr(cv2_mod.aruco, "CORNER_REFINE_SUBPIX"):
            params.cornerRefinementMethod = cv2_mod.aruco.CORNER_REFINE_SUBPIX
        detector = cv2_mod.aruco.ArucoDetector(dictionary, params)
        corners, ids, _rejected = detector.detectMarkers(gray)
        return corners, ids

    params = cv2_mod.aruco.DetectorParameters_create()
    corners, ids, _rejected = cv2_mod.aruco.detectMarkers(gray, dictionary, parameters=params)
    return corners, ids


class TrayHomographyCalibrator:
    """
    Detects 4 corner ArUco markers on the tray mat, warps the tilted frame into a
    metric bird's-eye view, and converts pixel/mask areas into physical cm^2.

    Falls back gracefully (rectified=False) when markers are missing or occluded.
    """

    def __init__(self, spec: Optional[ArucoMatSpec] = None, enabled: bool = True):
        self.spec = spec or ArucoMatSpec()
        self.enabled = enabled

    @classmethod
    def from_config(cls, cfg: Dict[str, Any]) -> "TrayHomographyCalibrator":
        h_cfg = cfg.get("homography", {}) or {}
        enabled = bool(h_cfg.get("enabled", True))
        raw_ids = h_cfg.get("corner_ids", [0, 1, 2, 3])
        corner_ids = tuple(int(i) for i in raw_ids[:4])
        if len(corner_ids) != 4:
            corner_ids = (0, 1, 2, 3)

        spec = ArucoMatSpec(
            dictionary_name=str(h_cfg.get("dictionary", "DICT_4X4_50")),
            corner_ids=corner_ids,  # type: ignore[arg-type]
            span_width_cm=float(h_cfg.get("span_width_cm", 24.0)),
            span_height_cm=float(h_cfg.get("span_height_cm", 16.0)),
            px_per_cm=float(h_cfg.get("px_per_cm", 30.0)),
        )
        return cls(spec=spec, enabled=enabled)

    def detect_corner_centers(
        self, image_bgr: np.ndarray
    ) -> Tuple[Dict[int, Tuple[float, float]], List[int]]:
        """Detect ArUco markers and return mapping {marker_id: (cx, cy)} plus all detected IDs."""
        import cv2

        if image_bgr.ndim == 3:
            gray = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2GRAY)
        else:
            gray = image_bgr

        dictionary = _get_aruco_dictionary(cv2, self.spec.dictionary_name)
        corners, ids = _detect_aruco_markers(cv2, gray, dictionary)

        if ids is None or len(ids) == 0:
            return {}, []

        centers: Dict[int, Tuple[float, float]] = {}
        detected_ids: List[int] = []
        flat_ids = np.asarray(ids).reshape(-1)
        for corner_arr, marker_id in zip(corners, flat_ids):
            mid = int(marker_id)
            pts = np.asarray(corner_arr, dtype=np.float64).reshape(-1, 2)
            cx = float(pts[:, 0].mean())
            cy = float(pts[:, 1].mean())
            centers[mid] = (cx, cy)
            detected_ids.append(mid)

        return centers, sorted(set(detected_ids))

    def rectify_array(self, image_bgr: np.ndarray) -> RectificationResult:
        """
        Attempt perspective rectification on a BGR numpy image.
        Returns `rectified=False` with original image when fewer than 4 corner markers are found.
        """
        if not self.enabled or image_bgr is None or image_bgr.size == 0:
            return RectificationResult(rectified=False, image_bgr=image_bgr)

        try:
            import cv2

            centers, detected_ids = self.detect_corner_centers(image_bgr)
            required = self.spec.corner_ids
            if not all(cid in centers for cid in required):
                return RectificationResult(
                    rectified=False,
                    image_bgr=image_bgr,
                    detected_marker_ids=detected_ids,
                )

            src_pts = np.array([centers[cid] for cid in required], dtype=np.float32)
            out_w = self.spec.rectified_width_px
            out_h = self.spec.rectified_height_px
            dst_pts = np.array(
                [
                    [0.0, 0.0],
                    [float(out_w), 0.0],
                    [float(out_w), float(out_h)],
                    [0.0, float(out_h)],
                ],
                dtype=np.float32,
            )

            homography = cv2.getPerspectiveTransform(src_pts, dst_pts)
            warped = cv2.warpPerspective(
                image_bgr,
                homography,
                (out_w, out_h),
                flags=cv2.INTER_LINEAR,
            )

            return RectificationResult(
                rectified=True,
                image_bgr=warped,
                homography_matrix=homography,
                rectified_area_cm2=self.spec.rectified_area_cm2,
                px_per_cm=self.spec.px_per_cm,
                detected_marker_ids=detected_ids,
            )
        except Exception as exc:
            logger.warning("ArUco homography rectification failed (%s); falling back to area_ratio.", exc)
            return RectificationResult(rectified=False, image_bgr=image_bgr)

    def rectify_bytes(
        self,
        image_bytes: Optional[bytes],
        *,
        jpeg_quality: int = 92,
    ) -> RectificationResult:
        """Decode image bytes, rectify if 4 corner ArUco markers are present, and re-encode JPEG."""
        if not self.enabled or not image_bytes:
            return RectificationResult(rectified=False, image_bytes=image_bytes)

        try:
            import cv2

            arr = np.frombuffer(image_bytes, dtype=np.uint8)
            img_bgr = cv2.imdecode(arr, cv2.IMREAD_COLOR)
            if img_bgr is None:
                return RectificationResult(rectified=False, image_bytes=image_bytes)

            result = self.rectify_array(img_bgr)
            if not result.rectified or result.image_bgr is None:
                result.image_bytes = image_bytes
                return result

            ok, buf = cv2.imencode(
                ".jpg",
                result.image_bgr,
                [int(cv2.IMWRITE_JPEG_QUALITY), int(jpeg_quality)],
            )
            if not ok:
                return RectificationResult(rectified=False, image_bytes=image_bytes)

            result.image_bytes = buf.tobytes()
            return result
        except Exception as exc:
            logger.warning("Failed to rectify image bytes (%s); using raw image.", exc)
            return RectificationResult(rectified=False, image_bytes=image_bytes)

    def mask_area_cm2(self, binary_mask: np.ndarray) -> float:
        """Compute physical area (cm^2) of a binary mask in rectified bird's-eye coordinates."""
        if binary_mask.size == 0:
            return 0.0
        # Handle masks at a different resolution than rectified_width_px x rectified_height_px
        mh, mw = binary_mask.shape[:2]
        ratio = float(np.count_nonzero(binary_mask)) / float(max(mh * mw, 1))
        return round(ratio * self.spec.rectified_area_cm2, 4)

    def area_ratio_to_cm2(self, area_ratio: float) -> float:
        """Convert normalized area_ratio in rectified view into physical cm^2."""
        clamped = min(max(float(area_ratio), 0.0), 1.0)
        return round(clamped * self.spec.rectified_area_cm2, 2)
