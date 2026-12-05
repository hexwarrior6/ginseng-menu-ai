"""Mock vision backend for hardware-free development and contract integration."""

from __future__ import annotations

import base64
from typing import List, Optional, Tuple

from .base import RawDetection, VisionBackend

# 1x1 transparent PNG placeholder so annotated_image_base64 is always valid image data
_PLACEHOLDER_PNG_B64 = (
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
)


class MockVisionBackend(VisionBackend):
    backend_name = "mock"
    npu_ready = False

    def predict(
        self,
        image_bytes: Optional[bytes],
        *,
        mode: str,
        tray_id: str,
    ) -> Tuple[List[RawDetection], str]:
        tid_lower = tray_id.lower()

        # Special trigger for testing confidence-gated cloud VLM fallback
        if "lowconf" in tid_lower or "unknown" in tid_lower:
            detections = [
                RawDetection(name="unknown_dish", confidence=0.41, area_ratio=0.14),
                RawDetection(name="steamed_rice", confidence=0.88, area_ratio=0.12 if mode == "after" else 0.24),
            ]
        elif mode == "before":
            detections = [
                RawDetection(name="braised_pork", confidence=0.93, area_ratio=0.18),
                RawDetection(name="steamed_rice", confidence=0.95, area_ratio=0.25),
                RawDetection(name="stir_fried_greens", confidence=0.89, area_ratio=0.16),
            ]
        else:
            # mode == "after": simulate realistic partial leftovers
            detections = [
                RawDetection(name="braised_pork", confidence=0.91, area_ratio=0.063),       # ~35% leftover
                RawDetection(name="steamed_rice", confidence=0.92, area_ratio=0.075),       # ~30% leftover
                RawDetection(name="stir_fried_greens", confidence=0.86, area_ratio=0.024),  # ~15% leftover
            ]

        annotated_b64 = (
            base64.b64encode(image_bytes).decode("utf-8") if image_bytes else _PLACEHOLDER_PNG_B64
        )
        return detections, annotated_b64
