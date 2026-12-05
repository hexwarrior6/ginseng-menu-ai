"""Unit tests for OverheadCamera, auto-capture integration, and Ultralytics RKNN NPU detection."""

from __future__ import annotations

from pathlib import Path
from typing import List, Optional, Tuple

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.backends.base import RawDetection, VisionBackend
from app.backends.ultralytics_backend import UltralyticsVisionBackend
from app.camera import CameraConfig, OverheadCamera
from app.main import VisionServiceContainer, create_app
from app.schemas import AnalyzeRequest


class _FakeVideoCapture:
    """In-memory VideoCapture stub recording set() calls, warmup reads, and release()."""

    def __init__(self, opened: bool = True, frames_count: int = 8):
        self._opened = opened
        self._reads = 0
        self._max_reads = frames_count
        self.props = {}
        self.released = False

    def isOpened(self) -> bool:
        return self._opened

    def set(self, prop_id: int, value: float) -> bool:
        self.props[prop_id] = value
        return True

    def read(self):
        self._reads += 1
        if self._reads > self._max_reads:
            return False, None
        # Encode read counter into pixel value so we verify warmup frames were discarded
        frame = np.full((120, 160, 3), min(self._reads * 25, 255), dtype=np.uint8)
        return True, frame

    def release(self):
        self.released = True


class _RecordingNonMockBackend(VisionBackend):
    backend_name = "ultralytics"
    npu_ready = True

    def __init__(self):
        self.received_images: List[Optional[bytes]] = []

    def predict(
        self,
        image_bytes: Optional[bytes],
        *,
        mode: str,
        tray_id: str,
    ) -> Tuple[List[RawDetection], str]:
        self.received_images.append(image_bytes)
        return [RawDetection(name="steamed_rice", confidence=0.95, area_ratio=0.22)], ""


def test_overhead_camera_usb_warmup_and_release():
    fake_cap = _FakeVideoCapture(opened=True, frames_count=10)
    cam = OverheadCamera(
        CameraConfig(device_index=1, width=1280, height=720, warmup_frames=4, jpeg_quality=88),
        capture_factory=lambda _idx: fake_cap,
    )

    jpeg_bytes, source = cam.capture_jpeg()
    assert source == "usb_camera"
    assert fake_cap.released is True
    assert fake_cap._reads == 5  # 4 warmup + 1 final frame
    assert fake_cap.props[cv2.CAP_PROP_FRAME_WIDTH] == 1280.0
    assert fake_cap.props[cv2.CAP_PROP_FRAME_HEIGHT] == 720.0

    decoded = cv2.imdecode(np.frombuffer(jpeg_bytes, dtype=np.uint8), cv2.IMREAD_COLOR)
    assert decoded is not None
    assert decoded.shape == (120, 160, 3)
    # 5th frame has pixel value 5 * 25 = 125 (JPEG compression within +-5)
    assert abs(int(decoded[60, 80, 0]) - 125) <= 5


def test_overhead_camera_fallback_dir_and_cycling(tmp_path: Path):
    img1 = np.full((80, 100, 3), 40, dtype=np.uint8)
    img2 = np.full((80, 100, 3), 200, dtype=np.uint8)
    cv2.imwrite(str(tmp_path / "01_first.jpg"), img1)
    cv2.imwrite(str(tmp_path / "02_second.png"), img2)

    cam = OverheadCamera(
        CameraConfig(device_index=99, fallback_dir=tmp_path, allow_mock_fallback=False),
        capture_factory=lambda _idx: _FakeVideoCapture(opened=False),
    )

    b1, src1 = cam.capture_jpeg()
    b2, src2 = cam.capture_jpeg()
    assert src1 == "fallback_dir"
    assert src2 == "fallback_dir"
    d1 = cv2.imdecode(np.frombuffer(b1, dtype=np.uint8), cv2.IMREAD_COLOR)
    d2 = cv2.imdecode(np.frombuffer(b2, dtype=np.uint8), cv2.IMREAD_COLOR)
    assert int(d1.mean()) < 60
    assert int(d2.mean()) > 180


def test_overhead_camera_mock_fallback_and_strict_mode(tmp_path: Path):
    cam = OverheadCamera(
        CameraConfig(device_index=99, fallback_dir=tmp_path / "missing", allow_mock_fallback=True),
        capture_factory=lambda _idx: _FakeVideoCapture(opened=False),
    )
    data, src = cam.capture_jpeg()
    assert src == "mock_frame"
    assert data[:2] == b"\xff\xd8"  # valid JPEG SOI marker

    strict_cam = OverheadCamera(
        CameraConfig(device_index=99, fallback_dir=tmp_path / "missing", allow_mock_fallback=False),
        capture_factory=lambda _idx: _FakeVideoCapture(opened=False),
    )
    with pytest.raises(RuntimeError):
        strict_cam.capture_jpeg()


def test_service_auto_captures_when_non_mock_and_no_image_base64(tmp_path: Path):
    backend = _RecordingNonMockBackend()
    cam = OverheadCamera(
        CameraConfig(allow_mock_fallback=True),
        capture_factory=lambda _idx: _FakeVideoCapture(opened=False),
    )
    container = VisionServiceContainer(backend_override=backend, camera_override=cam)
    container.calibration.state_store_path = tmp_path / "tray_sessions.json"
    container.calibration._sessions = {}
    container.ablation_log_csv = tmp_path / "ablation.csv"

    resp = container.analyze(AnalyzeRequest(tray_id="T_CAM_01", mode="before", user_id="u1"))
    assert resp.source == "edge_npu"
    assert len(backend.received_images) == 1
    assert backend.received_images[0] is not None
    assert backend.received_images[0][:2] == b"\xff\xd8"


def test_ultralytics_backend_rknn_npu_ready_detection(tmp_path: Path):
    assert UltralyticsVisionBackend("models/canteen_seg_v0.pt").npu_ready is False
    assert UltralyticsVisionBackend("models/canteen_seg_v0.onnx").npu_ready is False
    assert UltralyticsVisionBackend("models/canteen_seg_v0.rknn").npu_ready is True
    assert UltralyticsVisionBackend("models/canteen_seg_rknn_model").npu_ready is True
    assert UltralyticsVisionBackend("models/canteen_seg_rknn_model/").npu_ready is True
    assert UltralyticsVisionBackend("models/canteen_seg_rknn_model/best.rknn").npu_ready is True

    # Verify /health exposes npu_ready=True when using an RKNN ultralytics model
    rknn_backend = UltralyticsVisionBackend("models/canteen_seg_rknn_model")
    container = VisionServiceContainer(backend_override=rknn_backend)
    container.calibration.state_store_path = tmp_path / "tray_sessions.json"
    container.ablation_log_csv = tmp_path / "ablation.csv"
    client = TestClient(create_app(container))
    health = client.get("/health").json()
    assert health["npu_ready"] is True
    assert health["backend"] == "ultralytics"
