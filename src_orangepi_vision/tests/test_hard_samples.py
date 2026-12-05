"""Unit tests for active-learning hard-sample collection and export script."""

from __future__ import annotations

import base64
import csv
import json
from pathlib import Path
from typing import List, Optional

from app.backends.base import RawDetection
from app.cloud.vlm_fallback import CloudVLMFallback
from app.main import VisionServiceContainer
from app.schemas import AnalyzeRequest
from scripts.export_hard_samples import (
    export_finetune_manifest,
    load_hard_samples,
    render_summary_markdown,
    summarize_hard_samples,
)


class _StubCloudVLM(CloudVLMFallback):
    def __init__(self, fail: bool = False):
        super().__init__(provider="gemini")
        self.fail = fail

    def analyze(
        self,
        image_bytes: Optional[bytes],
        *,
        mode: str,
        mime_type: str = "image/jpeg",
    ) -> List[RawDetection]:
        if self.fail:
            raise RuntimeError("Simulated cloud timeout")
        return [
            RawDetection(name="curry_chicken", confidence=0.93, area_ratio=0.16),
            RawDetection(name="steamed_rice", confidence=0.62, area_ratio=0.22),
        ]


def test_hard_sample_persisted_only_on_successful_cloud_fallback(tmp_path: Path):
    hard_dir = tmp_path / "hard_samples"
    container = VisionServiceContainer(cloud_override=_StubCloudVLM(fail=False))
    container.calibration.state_store_path = tmp_path / "tray_sessions.json"
    container.calibration._sessions = {}
    container.ablation_log_csv = tmp_path / "ablation.csv"
    container.hard_samples_dir = hard_dir

    fake_jpeg = b"\xff\xd8\xff\xe0hard-sample-jpeg"
    img_b64 = base64.b64encode(fake_jpeg).decode("utf-8")

    # 1. Normal high-confidence edge hit -> must NOT write to hard_samples
    ok_resp = container.analyze(
        AnalyzeRequest(tray_id="T_NORMAL_01", mode="before", user_id="u1", image_base64=img_b64)
    )
    assert ok_resp.source == "edge_npu"
    assert load_hard_samples(hard_dir) == []

    # 2. Low-confidence / unknown dish -> cloud VLM succeeds -> persisted to hard_samples
    cloud_resp = container.analyze(
        AnalyzeRequest(tray_id="T_lowconf_02", mode="before", user_id="u2", image_base64=img_b64)
    )
    assert cloud_resp.source == "cloud_vlm"

    samples = load_hard_samples(hard_dir)
    assert len(samples) == 1
    rec = samples[0]
    assert rec["tray_id"] == "T_lowconf_02"
    assert rec["trigger_reason"] == "unknown_dish"
    assert rec["cloud_provider"] == "gemini"
    assert (hard_dir / rec["image_file"]).read_bytes() == fake_jpeg
    assert (hard_dir / "manifest.jsonl").is_file()

    # 3. Cloud fallback failure -> must NOT append bogus hard sample
    failing_container = VisionServiceContainer(cloud_override=_StubCloudVLM(fail=True))
    failing_container.calibration.state_store_path = tmp_path / "tray_sessions2.json"
    failing_container.ablation_log_csv = tmp_path / "ablation2.csv"
    failing_container.hard_samples_dir = hard_dir
    fail_resp = failing_container.analyze(
        AnalyzeRequest(tray_id="T_lowconf_03", mode="after", user_id="u3", image_base64=img_b64)
    )
    assert fail_resp.source == "edge_npu"
    assert len(load_hard_samples(hard_dir)) == 1


def test_export_hard_samples_summary_and_manifests(tmp_path: Path):
    hard_dir = tmp_path / "hard_samples"
    (hard_dir / "images").mkdir(parents=True)
    (hard_dir / "labels").mkdir(parents=True)

    (hard_dir / "images" / "s1.jpg").write_bytes(b"\xff\xd8\xffs1")
    (hard_dir / "images" / "s2.jpg").write_bytes(b"\xff\xd8\xffs2")

    rec1 = {
        "sample_id": "s1",
        "timestamp_utc": "2026-12-06T04:00:00Z",
        "tray_id": "T1",
        "mode": "before",
        "trigger_reason": "unknown_dish",
        "image_file": "images/s1.jpg",
        "edge_detections": [{"name": "unknown_dish", "confidence": 0.41, "area_ratio": 0.14}],
        "cloud_detections": [
            {"name": "curry_chicken", "confidence": 0.94, "area_ratio": 0.14},
            {"name": "steamed_rice", "confidence": 0.90, "area_ratio": 0.22},
        ],
    }
    rec2 = {
        "sample_id": "s2",
        "timestamp_utc": "2026-12-06T04:05:00Z",
        "tray_id": "T2",
        "mode": "after",
        "trigger_reason": "low_confidence",
        "image_file": "images/s2.jpg",
        "edge_detections": [{"name": "braised_pork", "confidence": 0.55, "area_ratio": 0.10}],
        "cloud_detections": [
            {"name": "curry_chicken", "confidence": 0.65, "area_ratio": 0.10},
        ],
    }
    (hard_dir / "labels" / "s1.json").write_text(json.dumps(rec1), encoding="utf-8")
    (hard_dir / "labels" / "s2.json").write_text(json.dumps(rec2), encoding="utf-8")

    samples = load_hard_samples(hard_dir)
    assert len(samples) == 2

    summary = summarize_hard_samples(samples, hard_samples_dir=hard_dir, min_confidence=0.70)
    assert summary["total_samples"] == 2
    assert summary["eligible_for_finetune"] == 1  # s2 is below 0.70
    assert summary["cloud_dish_counts"]["curry_chicken"] == 2
    assert summary["by_trigger_reason"]["unknown_dish"] == 1
    assert summary["by_trigger_reason"]["low_confidence"] == 1
    assert "unknown_dish -> curry_chicken" in summary["edge_to_cloud_transitions"]

    out_dir = tmp_path / "exports"
    json_path, csv_path, md_path = export_finetune_manifest(
        samples,
        hard_samples_dir=hard_dir,
        output_dir=out_dir,
        min_confidence=0.70,
    )
    exported = json.loads(json_path.read_text(encoding="utf-8"))
    assert len(exported["items"]) == 1
    assert exported["items"][0]["sample_id"] == "s1"

    with open(csv_path, "r", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 1
    assert rows[0]["dishes"] == "curry_chicken;steamed_rice"

    md = md_path.read_text(encoding="utf-8")
    assert "Active-Learning Hard-Sample Summary" in md
    assert "`curry_chicken`" in md
    assert render_summary_markdown(summary) == md
