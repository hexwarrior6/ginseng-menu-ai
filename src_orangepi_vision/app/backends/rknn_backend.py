"""RK3588S NPU (RKNNLite) backend stub for Orange Pi 5 deployment."""

from __future__ import annotations

from typing import List, Optional, Tuple

from .base import RawDetection, VisionBackend


class RKNNVisionBackend(VisionBackend):
    backend_name = "rknn"
    npu_ready = True

    def __init__(self, model_path: str, imgsz: int = 640):
        self.model_path = model_path
        self.imgsz = imgsz
        self._rknn = None

    def _ensure_loaded(self):
        if self._rknn is not None:
            return
        try:
            from rknnlite.api import RKNNLite
        except ImportError as exc:
            raise RuntimeError(
                "rknn-toolkit-lite2 is only available on Orange Pi 5 (RK3588S). "
                "Use backend='mock' or 'ultralytics' on non-RKNN machines."
            ) from exc

        rknn = RKNNLite()
        ret = rknn.load_rknn(self.model_path)
        if ret != 0:
            raise RuntimeError(f"Failed to load RKNN model: {self.model_path}")
        ret = rknn.init_runtime(core_mask=RKNNLite.NPU_CORE_AUTO)
        if ret != 0:
            raise RuntimeError("Failed to initialize RK3588S NPU runtime.")
        self._rknn = rknn

    def predict(
        self,
        image_bytes: Optional[bytes],
        *,
        mode: str,
        tray_id: str,
    ) -> Tuple[List[RawDetection], str]:
        self._ensure_loaded()
        raise NotImplementedError(
            "RKNN YOLO-Seg post-processing will be finalized during Step 8 on Orange Pi 5 hardware."
        )
