"""CanteenPulse Orange Pi 5 FastAPI Edge Vision Service."""

from __future__ import annotations

import base64
import csv
import json
import logging
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import yaml
from dotenv import load_dotenv
from fastapi import FastAPI

from .backends.base import RawDetection, VisionBackend
from .backends.mock_backend import MockVisionBackend
from .backends.rknn_backend import RKNNVisionBackend
from .backends.ultralytics_backend import UltralyticsVisionBackend
from .calibration.energy import DishCalibrationEngine
from .calibration.homography import TrayHomographyCalibrator
from .camera import OverheadCamera
from .cloud.vlm_fallback import CloudVLMFallback
from .schemas import AnalyzeRequest, AnalyzeResponse, HealthResponse

load_dotenv()
logger = logging.getLogger("canteenpulse.vision")

SERVICE_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG_PATH = SERVICE_ROOT / "config" / "vision.yaml"


class VisionServiceContainer:
    """Holds backend, confidence-gated router, cloud fallback, and calibration engine."""

    def __init__(
        self,
        config_path: Path = DEFAULT_CONFIG_PATH,
        backend_override: Optional[VisionBackend] = None,
        cloud_override: Optional[CloudVLMFallback] = None,
        camera_override: Optional[OverheadCamera] = None,
    ):
        with open(config_path, "r", encoding="utf-8") as f:
            self.cfg: Dict[str, Any] = yaml.safe_load(f) or {}

        svc_cfg = self.cfg.get("service", {})
        cam_cfg = self.cfg.get("camera", {})
        inf_cfg = self.cfg.get("inference", {})
        cloud_cfg = self.cfg.get("cloud_fallback", {})
        cal_cfg = self.cfg.get("calibration", {})
        log_cfg = self.cfg.get("logging", {})
        al_cfg = self.cfg.get("active_learning", {})

        self.mode: str = svc_cfg.get("mode", "standby")
        self.camera: OverheadCamera = camera_override or OverheadCamera.from_config(cam_cfg, SERVICE_ROOT)
        self.confidence_threshold: float = float(
            os.getenv("VISION_CONFIDENCE_THRESHOLD", inf_cfg.get("confidence_threshold", 0.70))
        )
        self.cloud_enabled: bool = bool(cloud_cfg.get("enabled", True))

        dishes_path = SERVICE_ROOT / cal_cfg.get("dishes_config", "config/dishes_lca.yaml")
        state_store = SERVICE_ROOT / cal_cfg.get("state_store_path", "data/tray_sessions.json")
        tray_area_cm2 = float(cal_cfg.get("tray_area_cm2", 900.0))
        self.calibration = DishCalibrationEngine(
            dishes_path,
            state_store_path=state_store,
            tray_area_cm2=tray_area_cm2,
        )
        self.homography = TrayHomographyCalibrator.from_config(cal_cfg)

        if backend_override is not None:
            self.backend = backend_override
        else:
            backend_type = (
                os.getenv("VISION_BACKEND") or inf_cfg.get("backend", "mock")
            ).strip().lower()
            model_path = str(SERVICE_ROOT / inf_cfg.get("model_path", "models/canteen_seg_v0.pt"))
            imgsz = int(inf_cfg.get("imgsz", 640))
            iou = float(inf_cfg.get("iou_threshold", 0.45))

            if backend_type == "mock":
                self.backend = MockVisionBackend()
            elif backend_type == "ultralytics":
                self.backend = UltralyticsVisionBackend(model_path=model_path, imgsz=imgsz, iou_threshold=iou)
            elif backend_type == "rknn":
                self.backend = RKNNVisionBackend(model_path=model_path, imgsz=imgsz)
            else:
                raise ValueError(f"Unsupported VISION_BACKEND: {backend_type}")

        self.cloud_vlm = cloud_override or CloudVLMFallback(
            provider=cloud_cfg.get("provider", "gemini"),
            gemini_model=cloud_cfg.get("gemini_model", "gemini-4-hydrogen"),
            openai_model=cloud_cfg.get("openai_model", "gpt-4o-mini"),
            known_dishes=self.calibration.known_dish_names,
        )

        self.ablation_log_csv = SERVICE_ROOT / log_cfg.get("ablation_log_csv", "data/ablation_runs.csv")
        self.active_learning_enabled: bool = bool(al_cfg.get("enabled", True))
        self.hard_samples_dir = SERVICE_ROOT / al_cfg.get("hard_samples_dir", "data/hard_samples")

    def should_route_to_cloud(self, detections: List[RawDetection]) -> bool:
        if not self.cloud_enabled:
            return False
        if not detections:
            return True
        known = set(self.calibration.known_dish_names)
        for det in detections:
            if det.confidence < self.confidence_threshold:
                return True
            if det.name == "unknown_dish" or (known and det.name not in known):
                return True
        return False

    def _classify_cloud_trigger_reason(self, detections: List[RawDetection]) -> str:
        if not detections:
            return "empty_edge"
        known = set(self.calibration.known_dish_names)
        for det in detections:
            if det.name == "unknown_dish" or (known and det.name not in known):
                return "unknown_dish"
        return "low_confidence"

    @staticmethod
    def _serialize_detections(detections: List[RawDetection]) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        for det in detections:
            item: Dict[str, Any] = {
                "name": det.name,
                "confidence": round(float(det.confidence), 4),
                "area_ratio": round(float(det.area_ratio), 4),
            }
            if det.bbox is not None:
                item["bbox"] = list(det.bbox)
            out.append(item)
        return out

    def _record_hard_sample(
        self,
        *,
        tray_id: str,
        mode: str,
        user_id: str,
        raw_image_bytes: Optional[bytes],
        edge_detections: List[RawDetection],
        cloud_detections: List[RawDetection],
        homography_calibrated: bool,
    ) -> Optional[Path]:
        """Persist raw frame and cloud VLM structured labels for active-learning fine-tuning."""
        if not self.active_learning_enabled:
            return None
        try:
            images_dir = self.hard_samples_dir / "images"
            labels_dir = self.hard_samples_dir / "labels"
            images_dir.mkdir(parents=True, exist_ok=True)
            labels_dir.mkdir(parents=True, exist_ok=True)

            safe_tray = re.sub(r"[^A-Za-z0-9_.-]+", "_", tray_id).strip("_") or "tray"
            sample_id = f"{int(time.time() * 1000)}_{safe_tray}_{mode}"

            image_rel: Optional[str] = None
            if raw_image_bytes:
                img_path = images_dir / f"{sample_id}.jpg"
                img_path.write_bytes(raw_image_bytes)
                image_rel = f"images/{sample_id}.jpg"

            record: Dict[str, Any] = {
                "sample_id": sample_id,
                "timestamp_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "tray_id": tray_id,
                "mode": mode,
                "user_id": user_id,
                "trigger_reason": self._classify_cloud_trigger_reason(edge_detections),
                "confidence_threshold": self.confidence_threshold,
                "edge_backend": self.backend.backend_name,
                "cloud_provider": self.cloud_vlm.provider,
                "homography_calibrated": homography_calibrated,
                "image_file": image_rel,
                "edge_detections": self._serialize_detections(edge_detections),
                "cloud_detections": self._serialize_detections(cloud_detections),
            }

            label_path = labels_dir / f"{sample_id}.json"
            label_path.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")

            manifest_path = self.hard_samples_dir / "manifest.jsonl"
            with open(manifest_path, "a", encoding="utf-8") as mf:
                mf.write(json.dumps(record, ensure_ascii=False) + "\n")

            return label_path
        except Exception as exc:
            logger.warning("Failed to persist active-learning hard sample: %s", exc)
            return None

    def _append_ablation_log(
        self,
        *,
        tray_id: str,
        mode: str,
        source: str,
        inference_ms: int,
        top_confidence: float,
        cloud_called: bool,
    ) -> None:
        try:
            self.ablation_log_csv.parent.mkdir(parents=True, exist_ok=True)
            is_new = not self.ablation_log_csv.exists()
            with open(self.ablation_log_csv, "a", newline="", encoding="utf-8") as f:
                writer = csv.writer(f)
                if is_new:
                    writer.writerow(
                        [
                            "run_id",
                            "tray_id",
                            "strategy",
                            "mode",
                            "source",
                            "inference_ms",
                            "top_confidence",
                            "cloud_called",
                            "is_correct",
                            "notes",
                        ]
                    )
                writer.writerow(
                    [
                        int(time.time() * 1000),
                        tray_id,
                        "hybrid",
                        mode,
                        source,
                        inference_ms,
                        round(top_confidence, 4),
                        int(cloud_called),
                        "",
                        "",
                    ]
                )
        except Exception as exc:
            logger.warning("Failed to append ablation log: %s", exc)

    def analyze(self, req: AnalyzeRequest) -> AnalyzeResponse:
        t0 = time.perf_counter()
        if req.image_base64:
            image_bytes: Optional[bytes] = base64.b64decode(req.image_base64)
        elif self.backend.backend_name != "mock":
            image_bytes, capture_src = self.camera.capture_jpeg()
            logger.debug("Auto-captured frame for tray_id=%s via %s", req.tray_id, capture_src)
        else:
            image_bytes = None

        raw_image_bytes = image_bytes
        rect_result = self.homography.rectify_bytes(image_bytes) if image_bytes else None
        homography_calibrated = bool(rect_result and rect_result.rectified)
        infer_image_bytes = (
            rect_result.image_bytes
            if homography_calibrated and rect_result is not None
            else image_bytes
        )
        rectified_area_cm2 = (
            rect_result.rectified_area_cm2
            if homography_calibrated and rect_result is not None
            else None
        )

        edge_detections, annotated_b64 = self.backend.predict(
            infer_image_bytes,
            mode=req.mode,
            tray_id=req.tray_id,
        )

        source = "edge_npu"
        final_detections = edge_detections
        cloud_called = False

        if self.should_route_to_cloud(edge_detections):
            try:
                cloud_detections = self.cloud_vlm.analyze(infer_image_bytes, mode=req.mode)
                if cloud_detections:
                    final_detections = cloud_detections
                    source = "cloud_vlm"
                    cloud_called = True
                    self._record_hard_sample(
                        tray_id=req.tray_id,
                        mode=req.mode,
                        user_id=req.user_id,
                        raw_image_bytes=raw_image_bytes,
                        edge_detections=edge_detections,
                        cloud_detections=cloud_detections,
                        homography_calibrated=homography_calibrated,
                    )
            except Exception as exc:
                logger.warning(
                    "Cloud VLM fallback failed for tray_id=%s (%s); keeping edge detections.",
                    req.tray_id,
                    exc,
                )

        dishes, overall_leftover, total_leftover_g, total_energy_wh = self.calibration.evaluate_tray(
            tray_id=req.tray_id,
            mode=req.mode,
            detections=final_detections,
            rectified_area_cm2=rectified_area_cm2,
        )

        elapsed_ms = int((time.perf_counter() - t0) * 1000)
        top_conf = max((d.confidence for d in dishes), default=0.0)
        self._append_ablation_log(
            tray_id=req.tray_id,
            mode=req.mode,
            source=source,
            inference_ms=elapsed_ms,
            top_confidence=top_conf,
            cloud_called=cloud_called,
        )

        return AnalyzeResponse(
            tray_id=req.tray_id,
            mode=req.mode,
            source=source,
            inference_ms=elapsed_ms,
            homography_calibrated=homography_calibrated,
            dishes=dishes,
            overall_leftover_ratio=overall_leftover,
            total_leftover_g=total_leftover_g,
            total_wasted_energy_wh=total_energy_wh,
            annotated_image_base64=annotated_b64,
        )


def create_app(container: Optional[VisionServiceContainer] = None) -> FastAPI:
    app = FastAPI(title="CanteenPulse Edge Vision Service", version="0.1.0")
    svc = container or VisionServiceContainer()

    @app.get("/health", response_model=HealthResponse)
    def health() -> HealthResponse:
        return HealthResponse(
            status="ok",
            npu_ready=svc.backend.npu_ready,
            mode=svc.mode,
            backend=svc.backend.backend_name,
        )

    @app.post("/api/vision/analyze", response_model=AnalyzeResponse)
    def analyze(req: AnalyzeRequest) -> AnalyzeResponse:
        return svc.analyze(req)

    return app


app = create_app()
