"""Cross-modal calibration: mask area ratio -> weight (g) -> embodied energy (Wh)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import yaml

from ..backends.base import RawDetection
from ..schemas import DishResult


class DishCalibrationEngine:
    """
    Converts segmented dish area ratios into estimated weights (g),
    pre/post-meal leftover ratios, and LCA embodied energy (Wh).
    """

    def __init__(
        self,
        dishes_yaml_path: str | Path,
        state_store_path: Optional[str | Path] = None,
        tray_area_cm2: float = 900.0,
    ):
        self.dishes_yaml_path = Path(dishes_yaml_path)
        self.state_store_path = Path(state_store_path) if state_store_path else None
        self.tray_area_cm2 = max(float(tray_area_cm2), 1.0)

        with open(self.dishes_yaml_path, "r", encoding="utf-8") as f:
            raw = yaml.safe_load(f) or {}

        self.default_dish: Dict[str, float] = raw.get(
            "default_dish",
            {
                "rho_g_per_full_tray_ratio": 650.0,
                "energy_wh_per_g": 4.50,
                "co2_g_per_g": 4.30,
            },
        )
        self.dishes: Dict[str, Dict] = raw.get("dishes", {})
        self._sessions: Dict[str, Dict[str, Any]] = self._load_sessions()

    @property
    def known_dish_names(self) -> List[str]:
        return list(self.dishes.keys())

    def _load_sessions(self) -> Dict[str, Dict[str, Any]]:
        if self.state_store_path and self.state_store_path.exists():
            try:
                return json.loads(self.state_store_path.read_text(encoding="utf-8"))
            except Exception:
                return {}
        return {}

    def _save_sessions(self) -> None:
        if not self.state_store_path:
            return
        self.state_store_path.parent.mkdir(parents=True, exist_ok=True)
        self.state_store_path.write_text(
            json.dumps(self._sessions, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def _dish_params(self, dish_name: str) -> Tuple[float, float]:
        cfg = self.dishes.get(dish_name, self.default_dish)
        rho = float(cfg.get("rho_g_per_full_tray_ratio", self.default_dish["rho_g_per_full_tray_ratio"]))
        wh_per_g = float(cfg.get("energy_wh_per_g", self.default_dish["energy_wh_per_g"]))
        return rho, wh_per_g

    def _estimate_weight_g(
        self,
        dish_name: str,
        area_ratio: float,
        area_cm2: Optional[float],
    ) -> float:
        cfg = self.dishes.get(dish_name, self.default_dish)
        if area_cm2 is not None:
            if "rho_g_per_cm2" in cfg:
                return round(area_cm2 * float(cfg["rho_g_per_cm2"]), 2)
            rho = float(cfg.get("rho_g_per_full_tray_ratio", self.default_dish["rho_g_per_full_tray_ratio"]))
            return round((area_cm2 / self.tray_area_cm2) * rho, 2)
        rho = float(cfg.get("rho_g_per_full_tray_ratio", self.default_dish["rho_g_per_full_tray_ratio"]))
        return round(area_ratio * rho, 2)

    @staticmethod
    def _unpack_before_metric(entry: Any, use_cm2: bool) -> Optional[float]:
        """Support both legacy float sessions (area_ratio) and dict sessions ({area_ratio, area_cm2})."""
        if entry is None:
            return None
        if isinstance(entry, dict):
            if use_cm2 and entry.get("area_cm2") is not None:
                return float(entry["area_cm2"])
            if entry.get("area_ratio") is not None:
                return float(entry["area_ratio"])
            return None
        return float(entry)

    def evaluate_tray(
        self,
        tray_id: str,
        mode: str,
        detections: List[RawDetection],
        *,
        rectified_area_cm2: Optional[float] = None,
    ) -> Tuple[List[DishResult], float, float, float]:
        """
        Compute per-dish metrics and tray totals.

        When `rectified_area_cm2` is provided (ArUco homography succeeded), computes
        real physical `area_cm2` for each dish and compares cm^2 across pre/post meals.
        Otherwise gracefully falls back to normalized `area_ratio`.

        Returns:
            (dish_results, overall_leftover_ratio, total_leftover_g, total_wasted_energy_wh)
        """
        # Aggregate duplicate masks of the same dish on one tray
        merged: Dict[str, RawDetection] = {}
        for det in detections:
            if det.name not in merged:
                merged[det.name] = RawDetection(
                    name=det.name,
                    confidence=det.confidence,
                    area_ratio=det.area_ratio,
                )
            else:
                prev = merged[det.name]
                prev.area_ratio = min(1.0, round(prev.area_ratio + det.area_ratio, 4))
                prev.confidence = max(prev.confidence, det.confidence)

        use_cm2 = rectified_area_cm2 is not None and rectified_area_cm2 > 0

        if mode == "before":
            self._sessions[tray_id] = {
                name: {
                    "area_ratio": det.area_ratio,
                    "area_cm2": round(det.area_ratio * rectified_area_cm2, 2) if use_cm2 else None,
                }
                for name, det in merged.items()
            }
            self._save_sessions()

            dish_results: List[DishResult] = []
            for name, det in merged.items():
                _, wh_per_g = self._dish_params(name)
                area_cm2 = round(det.area_ratio * rectified_area_cm2, 2) if use_cm2 else None
                est_weight_g = self._estimate_weight_g(name, det.area_ratio, area_cm2)
                est_energy_wh = round(est_weight_g * wh_per_g, 2)
                dish_results.append(
                    DishResult(
                        name=name,
                        confidence=round(det.confidence, 4),
                        area_ratio=round(det.area_ratio, 4),
                        area_cm2=area_cm2,
                        leftover_ratio=0.0,
                        est_weight_g=est_weight_g,
                        est_energy_wh=est_energy_wh,
                    )
                )
            return dish_results, 0.0, 0.0, 0.0

        # mode == "after"
        before_entries = self._sessions.get(tray_id, {})
        dish_results = []
        total_before_metric = 0.0
        total_after_metric = 0.0
        total_leftover_g = 0.0
        total_wasted_energy_wh = 0.0

        for name, det in merged.items():
            _, wh_per_g = self._dish_params(name)
            area_cm2 = round(det.area_ratio * rectified_area_cm2, 2) if use_cm2 else None
            est_weight_g = self._estimate_weight_g(name, det.area_ratio, area_cm2)
            est_energy_wh = round(est_weight_g * wh_per_g, 2)

            before_raw = before_entries.get(name)
            before_has_cm2 = isinstance(before_raw, dict) and before_raw.get("area_cm2") is not None
            compare_in_cm2 = use_cm2 and before_has_cm2
            current_metric = area_cm2 if compare_in_cm2 else det.area_ratio
            before_metric = self._unpack_before_metric(before_raw, use_cm2=compare_in_cm2)

            if before_metric and before_metric > 0 and current_metric is not None:
                leftover_ratio = min(1.0, current_metric / before_metric)
                total_before_metric += before_metric
                total_after_metric += min(current_metric, before_metric)
            else:
                # Fallback if pre-meal capture was skipped: compare against nominal 20% portion
                nominal = (0.20 * rectified_area_cm2) if use_cm2 else 0.20
                metric = area_cm2 if (use_cm2 and area_cm2 is not None) else det.area_ratio
                leftover_ratio = min(1.0, metric / nominal) if metric > 0 else 0.0
                total_before_metric += nominal
                total_after_metric += min(metric, nominal)

            total_leftover_g += est_weight_g
            total_wasted_energy_wh += est_energy_wh

            dish_results.append(
                DishResult(
                    name=name,
                    confidence=round(det.confidence, 4),
                    area_ratio=round(det.area_ratio, 4),
                    area_cm2=area_cm2,
                    leftover_ratio=round(leftover_ratio, 4),
                    est_weight_g=est_weight_g,
                    est_energy_wh=est_energy_wh,
                )
            )

        # Account for dishes that were present before meal and completely finished (0 leftover)
        for name, before_raw in before_entries.items():
            if name not in merged:
                before_has_cm2 = isinstance(before_raw, dict) and before_raw.get("area_cm2") is not None
                before_metric = self._unpack_before_metric(before_raw, use_cm2=(use_cm2 and before_has_cm2))
                if before_metric and before_metric > 0:
                    total_before_metric += before_metric

        overall_leftover_ratio = (
            round(min(1.0, total_after_metric / total_before_metric), 4)
            if total_before_metric > 0
            else 0.0
        )

        return (
            dish_results,
            overall_leftover_ratio,
            round(total_leftover_g, 2),
            round(total_wasted_energy_wh, 2),
        )
