"""Base interface for pluggable edge inference backends."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import List, Optional, Tuple


@dataclass
class RawDetection:
    name: str
    confidence: float
    area_ratio: float
    bbox: Optional[Tuple[int, int, int, int]] = None


class VisionBackend(ABC):
    """Abstract base class for mock, ultralytics (.pt/.onnx), and rknn backends."""

    backend_name: str = "base"
    npu_ready: bool = False

    @abstractmethod
    def predict(
        self,
        image_bytes: Optional[bytes],
        *,
        mode: str,
        tray_id: str,
    ) -> Tuple[List[RawDetection], str]:
        """
        Run segmentation/detection on a tray frame.

        Returns:
            (detections, annotated_image_base64)
        """
