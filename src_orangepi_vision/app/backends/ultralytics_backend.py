"""Ultralytics YOLO-Seg (.pt / .onnx / RKNN) backend for local PC and Orange Pi 5 NPU."""

from __future__ import annotations

import base64
import io
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from .base import RawDetection, VisionBackend


class UltralyticsVisionBackend(VisionBackend):
    backend_name = "ultralytics"
    npu_ready = False

    @staticmethod
    def is_rknn_model_path(model_path: str | Path) -> bool:
        """Return True if `model_path` points to a Rockchip RKNN model file or `*_rknn_model` directory."""
        path = Path(str(model_path))
        if path.suffix.lower() == ".rknn":
            return True
        name_lower = path.name.lower()
        if name_lower.endswith("_rknn_model"):
            return True
        return any(part.lower().endswith("_rknn_model") for part in path.parts)

    def __init__(self, model_path: str, imgsz: int = 640, iou_threshold: float = 0.45):
        self.model_path = model_path
        self.imgsz = imgsz
        self.iou_threshold = iou_threshold
        self.npu_ready = self.is_rknn_model_path(model_path)
        self._model = None

    def _ensure_loaded(self):
        if self._model is None:
            from ultralytics import YOLO

            self._model = YOLO(self.model_path)

    def predict(
        self,
        image_bytes: Optional[bytes],
        *,
        mode: str,
        tray_id: str,
    ) -> Tuple[List[RawDetection], str]:
        if not image_bytes:
            raise ValueError("UltralyticsVisionBackend requires image_bytes input.")

        self._ensure_loaded()
        import cv2
        import numpy as np
        from PIL import Image

        pil_img = Image.open(io.BytesIO(image_bytes)).convert("RGB")
        np_img = np.array(pil_img)
        h, w = np_img.shape[:2]
        total_pixels = float(max(h * w, 1))

        results = self._model.predict(
            source=np_img,
            imgsz=self.imgsz,
            iou=self.iou_threshold,
            conf=0.15,  # Keep low-confidence candidates so router can decide cloud fallback
            verbose=False,
        )
        res = results[0]
        names: Dict[int, str] = res.names or {}

        detections: List[RawDetection] = []
        boxes = res.boxes
        masks = res.masks

        if boxes is not None and len(boxes) > 0:
            for idx in range(len(boxes)):
                cls_id = int(boxes.cls[idx].item())
                conf = float(boxes.conf[idx].item())
                label = str(names.get(cls_id, f"class_{cls_id}")).lower().replace(" ", "_")

                if masks is not None and idx < len(masks.data):
                    mask_arr = masks.data[idx].cpu().numpy()
                    mh, mw = mask_arr.shape[:2]
                    area_ratio = float((mask_arr > 0.5).sum()) / float(max(mh * mw, 1))
                else:
                    x1, y1, x2, y2 = boxes.xyxy[idx].tolist()
                    area_ratio = max(0.0, (x2 - x1) * (y2 - y1)) / total_pixels

                x1, y1, x2, y2 = [int(v) for v in boxes.xyxy[idx].tolist()]
                detections.append(
                    RawDetection(
                        name=label,
                        confidence=round(conf, 4),
                        area_ratio=round(min(max(area_ratio, 0.0), 1.0), 4),
                        bbox=(x1, y1, x2, y2),
                    )
                )

        plotted_bgr = res.plot()
        ok, buf = cv2.imencode(".jpg", plotted_bgr, [int(cv2.IMWRITE_JPEG_QUALITY), 85])
        annotated_b64 = base64.b64encode(buf.tobytes()).decode("utf-8") if ok else ""
        return detections, annotated_b64
