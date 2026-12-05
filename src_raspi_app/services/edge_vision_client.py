"""HTTP client for calling the Orange Pi 5 edge vision service from Raspberry Pi 4B."""

from __future__ import annotations

import base64
import os
from pathlib import Path
from typing import Any, Dict, Optional

import requests

try:
    from config.model import edge_vision as _EDGE_CFG
except Exception:
    _EDGE_CFG = {}


def _get_base_url(base_url: Optional[str] = None) -> str:
    url = base_url or os.getenv("ORANGEPI_VISION_URL") or _EDGE_CFG.get("base_url") or "http://127.0.0.1:8000"
    return url.rstrip("/")


def check_edge_vision_health(base_url: Optional[str] = None, timeout_sec: float = 3.0) -> Dict[str, Any]:
    """Call GET /health on Orange Pi 5."""
    resp = requests.get(f"{_get_base_url(base_url)}/health", timeout=timeout_sec)
    resp.raise_for_status()
    return resp.json()


def analyze_tray_edge(
    tray_id: str,
    mode: str,
    *,
    user_id: str = "guest",
    image_path: Optional[str | Path] = None,
    image_base64: Optional[str] = None,
    base_url: Optional[str] = None,
    timeout_sec: Optional[float] = None,
) -> Dict[str, Any]:
    """Call POST /api/vision/analyze on Orange Pi 5 following the CanteenPulse contract."""
    if image_path and not image_base64:
        with open(image_path, "rb") as f:
            image_base64 = base64.b64encode(f.read()).decode("utf-8")

    payload: Dict[str, Any] = {
        "tray_id": tray_id,
        "mode": mode,
        "user_id": user_id,
    }
    if image_base64:
        payload["image_base64"] = image_base64

    timeout = timeout_sec or float(_EDGE_CFG.get("timeout_sec", 15.0))
    resp = requests.post(
        f"{_get_base_url(base_url)}/api/vision/analyze",
        json=payload,
        timeout=timeout,
    )
    resp.raise_for_status()
    return resp.json()
