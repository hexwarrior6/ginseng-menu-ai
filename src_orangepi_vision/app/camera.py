"""Overhead USB camera capture layer for Orange Pi 5 with directory and mock fallbacks."""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

logger = logging.getLogger("canteenpulse.vision.camera")

_IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}


@dataclass
class CameraConfig:
    device_index: int | str = 0
    width: int = 1280
    height: int = 720
    warmup_frames: int = 5
    jpeg_quality: int = 90
    fallback_dir: Optional[Path] = None
    allow_mock_fallback: bool = True


def _parse_device_index(raw: Any) -> int | str:
    if isinstance(raw, int):
        return raw
    s = str(raw).strip()
    if s.lstrip("-").isdigit():
        return int(s)
    return s


def _parse_bool(raw: Any, default: bool) -> bool:
    if raw is None:
        return default
    if isinstance(raw, bool):
        return raw
    return str(raw).strip().lower() in ("1", "true", "yes", "on")


class OverheadCamera:
    """
    Captures top-down canteen tray frames from a USB camera via OpenCV.

    Graceful fallback hierarchy (for hardware-free development / offline tests):
    1. USB camera (`cv2.VideoCapture`) with resolution config and warmup frame drop
    2. Local test image directory (`fallback_dir`) cycling through sorted images
    3. Synthetic in-memory tray placeholder JPEG (`allow_mock_fallback=True`)
    """

    def __init__(
        self,
        config: Optional[CameraConfig] = None,
        *,
        capture_factory: Optional[Callable[[int | str], Any]] = None,
    ):
        self.config = config or CameraConfig()
        self._capture_factory = capture_factory
        self._fallback_cursor = 0

    @classmethod
    def from_config(cls, cfg: Dict[str, Any], service_root: Path) -> "OverheadCamera":
        dev_raw = os.getenv("CAMERA_INDEX", cfg.get("device_index", 0))
        width = int(os.getenv("CAMERA_WIDTH", cfg.get("width", 1280)))
        height = int(os.getenv("CAMERA_HEIGHT", cfg.get("height", 720)))
        warmup = int(os.getenv("CAMERA_WARMUP_FRAMES", cfg.get("warmup_frames", 5)))
        quality = int(os.getenv("CAMERA_JPEG_QUALITY", cfg.get("jpeg_quality", 90)))

        fb_env = os.getenv("CAMERA_FALLBACK_DIR")
        fb_raw = fb_env if fb_env is not None else cfg.get("fallback_dir")
        fallback_dir: Optional[Path] = None
        if fb_raw:
            fb_path = Path(str(fb_raw))
            fallback_dir = fb_path if fb_path.is_absolute() else (service_root / fb_path)

        allow_mock = _parse_bool(
            os.getenv("CAMERA_ALLOW_MOCK_FALLBACK", cfg.get("allow_mock_fallback", True)),
            default=True,
        )

        return cls(
            CameraConfig(
                device_index=_parse_device_index(dev_raw),
                width=max(width, 160),
                height=max(height, 120),
                warmup_frames=max(warmup, 0),
                jpeg_quality=min(max(quality, 50), 100),
                fallback_dir=fallback_dir,
                allow_mock_fallback=allow_mock,
            )
        )

    def _encode_frame_jpeg(self, frame: Any) -> bytes:
        import cv2

        ok, buf = cv2.imencode(
            ".jpg",
            frame,
            [int(cv2.IMWRITE_JPEG_QUALITY), int(self.config.jpeg_quality)],
        )
        if not ok:
            raise RuntimeError("Failed to encode captured frame as JPEG.")
        return buf.tobytes()

    def _try_usb_capture(self) -> Optional[bytes]:
        try:
            import cv2
        except ImportError:
            logger.warning("OpenCV is not installed; skipping USB camera capture.")
            return None

        factory = self._capture_factory or cv2.VideoCapture
        cap = None
        try:
            cap = factory(self.config.device_index)
            if cap is None or not cap.isOpened():
                return None

            cap.set(cv2.CAP_PROP_FRAME_WIDTH, float(self.config.width))
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, float(self.config.height))

            # Discard warmup frames so auto-exposure & auto-white-balance settle
            for _ in range(self.config.warmup_frames):
                cap.read()

            ok, frame = cap.read()
            if not ok or frame is None:
                return None

            return self._encode_frame_jpeg(frame)
        except Exception as exc:
            logger.warning("USB camera capture failed (device=%s): %s", self.config.device_index, exc)
            return None
        finally:
            if cap is not None:
                try:
                    cap.release()
                except Exception:
                    pass

    def _list_fallback_images(self) -> List[Path]:
        fb_dir = self.config.fallback_dir
        if not fb_dir or not fb_dir.is_dir():
            return []
        return sorted(
            p for p in fb_dir.iterdir()
            if p.is_file() and p.suffix.lower() in _IMAGE_EXTENSIONS
        )

    def _try_fallback_dir(self) -> Optional[bytes]:
        images = self._list_fallback_images()
        if not images:
            return None

        chosen = images[self._fallback_cursor % len(images)]
        self._fallback_cursor += 1

        if chosen.suffix.lower() in (".jpg", ".jpeg"):
            return chosen.read_bytes()

        import cv2

        frame = cv2.imread(str(chosen))
        if frame is None:
            return None
        return self._encode_frame_jpeg(frame)

    def _synthesize_mock_jpeg(self) -> bytes:
        import cv2
        import numpy as np

        h, w = 480, 640
        canvas = np.full((h, w, 3), 235, dtype=np.uint8)
        # Draw a clean synthetic tray rectangle with two food-like regions
        cv2.rectangle(canvas, (60, 40), (w - 60, h - 40), (190, 190, 190), -1)
        cv2.rectangle(canvas, (60, 40), (w - 60, h - 40), (110, 110, 110), 3)
        cv2.circle(canvas, (220, 240), 75, (245, 245, 240), -1)  # rice bowl placeholder
        cv2.circle(canvas, (410, 220), 65, (60, 110, 175), -1)   # main dish placeholder
        cv2.putText(
            canvas,
            "CanteenPulse Mock Camera Frame",
            (130, 465),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.6,
            (80, 80, 80),
            2,
            cv2.LINE_AA,
        )
        return self._encode_frame_jpeg(canvas)

    def capture_jpeg(self) -> Tuple[bytes, str]:
        """
        Capture a single tray frame as JPEG bytes.

        Returns:
            (jpeg_bytes, source) where source is 'usb_camera' | 'fallback_dir' | 'mock_frame'.
        """
        usb_bytes = self._try_usb_capture()
        if usb_bytes:
            return usb_bytes, "usb_camera"

        fb_bytes = self._try_fallback_dir()
        if fb_bytes:
            logger.info("Using fallback test image from %s", self.config.fallback_dir)
            return fb_bytes, "fallback_dir"

        if self.config.allow_mock_fallback:
            logger.info("USB camera unavailable and fallback_dir empty; returning mock JPEG frame.")
            return self._synthesize_mock_jpeg(), "mock_frame"

        raise RuntimeError(
            f"Unable to capture frame from USB camera ({self.config.device_index}) "
            f"and no fallback image available in {self.config.fallback_dir}."
        )

    def capture_bytes(self) -> bytes:
        """Convenience wrapper returning only the captured JPEG bytes."""
        data, _ = self.capture_jpeg()
        return data
