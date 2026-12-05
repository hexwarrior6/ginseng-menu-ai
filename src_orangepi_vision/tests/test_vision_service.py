"""Contract and unit tests for CanteenPulse Edge Vision Service."""

from __future__ import annotations

import base64
from pathlib import Path
from typing import List, Optional

from fastapi.testclient import TestClient

from app.backends.base import RawDetection
from app.cloud.vlm_fallback import CloudVLMFallback
from app.main import VisionServiceContainer, create_app


class _StubCloudVLM(CloudVLMFallback):
    """Deterministic cloud VLM stub to verify confidence-gated routing offline."""

    def __init__(self):
        super().__init__(provider="gemini")
        self.calls = 0

    def analyze(
        self,
        image_bytes: Optional[bytes],
        *,
        mode: str,
        mime_type: str = "image/jpeg",
    ) -> List[RawDetection]:
        self.calls += 1
        return [
            RawDetection(name="curry_chicken", confidence=0.94, area_ratio=0.14),
            RawDetection(name="steamed_rice", confidence=0.92, area_ratio=0.12 if mode == "after" else 0.24),
        ]


def _make_client(tmp_path: Path):
    cloud_stub = _StubCloudVLM()
    container = VisionServiceContainer(cloud_override=cloud_stub)
    container.calibration.state_store_path = tmp_path / "tray_sessions.json"
    container.calibration._sessions = {}
    container.ablation_log_csv = tmp_path / "ablation_runs.csv"
    container.hard_samples_dir = tmp_path / "hard_samples"
    return TestClient(create_app(container)), cloud_stub


def test_health_contract(tmp_path: Path):
    client, _ = _make_client(tmp_path)
    resp = client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert "npu_ready" in body
    assert body["mode"] in ("standby", "active")


def test_before_and_after_leftover_pipeline(tmp_path: Path):
    client, cloud_stub = _make_client(tmp_path)

    # 1. Pre-meal capture
    before_resp = client.post(
        "/api/vision/analyze",
        json={"tray_id": "T20261205_001", "mode": "before", "user_id": "guest_01"},
    )
    assert before_resp.status_code == 200
    before = before_resp.json()
    assert before["source"] == "edge_npu"
    assert before["overall_leftover_ratio"] == 0.0
    assert before["total_leftover_g"] == 0.0
    assert len(before["dishes"]) == 3
    assert cloud_stub.calls == 0

    # 2. Post-meal capture
    after_resp = client.post(
        "/api/vision/analyze",
        json={"tray_id": "T20261205_001", "mode": "after", "user_id": "guest_01"},
    )
    assert after_resp.status_code == 200
    after = after_resp.json()
    assert after["source"] == "edge_npu"
    assert 0.20 <= after["overall_leftover_ratio"] <= 0.35
    assert after["total_leftover_g"] > 0
    assert after["total_wasted_energy_wh"] > 0
    assert after["annotated_image_base64"] != ""


def test_low_confidence_routes_to_cloud_vlm(tmp_path: Path):
    client, cloud_stub = _make_client(tmp_path)
    fake_img = base64.b64encode(b"fake-jpeg-bytes").decode("utf-8")

    resp = client.post(
        "/api/vision/analyze",
        json={
            "tray_id": "T20261205_lowconf_99",
            "mode": "before",
            "user_id": "guest_02",
            "image_base64": fake_img,
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["source"] == "cloud_vlm"
    assert cloud_stub.calls == 1
    names = {d["name"] for d in body["dishes"]}
    assert "curry_chicken" in names


def test_dishes_lca_config_has_cited_physically_consistent_factors():
    import yaml

    lca_path = Path(__file__).resolve().parent.parent / "config" / "dishes_lca.yaml"
    data = yaml.safe_load(lca_path.read_text(encoding="utf-8"))
    dishes = data["dishes"]
    assert len(dishes) == 8

    for name, cfg in dishes.items():
        assert cfg["energy_wh_per_g"] > 0, name
        assert cfg["co2_g_per_g"] > 0, name
        assert "Poore & Nemecek" in cfg.get("lca_source", ""), name

    # Physical hierarchy: animal meats > plant protein/staples > leafy greens
    assert dishes["braised_pork"]["energy_wh_per_g"] > dishes["braised_tofu"]["energy_wh_per_g"]
    assert dishes["fried_chicken"]["co2_g_per_g"] > dishes["steamed_rice"]["co2_g_per_g"]
    assert dishes["steamed_rice"]["co2_g_per_g"] > dishes["stir_fried_greens"]["co2_g_per_g"]
