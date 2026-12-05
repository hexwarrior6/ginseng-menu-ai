"""Cross-modal calibration: mask area ratio -> weight (g) -> embodied energy (Wh)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import yaml

from ..backends.base import RawDetection
from ..schemas import DishResult


class DishCalibrationEngine:
    """
    Converts segmented dish area ratios into estimated weights (g),
    pre/post-meal leftover ratios, and LCA embodied energy (Wh).
    """

    def __init__(self, dishes_yaml_path: str | Path, state_store_path: Optional[str | Path] = None):
        self.dishes_yaml_path = Path(dishes_yaml_path)
        self.state_store_path = Path(state_store_path) if state_store_path else None

        with open(self.dishes_yaml_path, "r", encoding="utf-8") as f:
            raw = yaml.safe_load(f) or {}

        self.default_dish: Dict[str, float] = raw.get(
            "default_dish",
            {
                "rho_g_per_full_tray_ratio": 650.0,
                "energy_wh_per_g": 2.20,
                "co2_g_per_g": 2.50,
            },
        )
        self.dishes: Dict[str, Dict] = raw.get("dishes", {})
        self._sessions: Dict[str, Dict[str, float]] = self._load_sessions()

    @property
    def known_dish_names(self) -> List[str]:
        return list(self.dishes.keys())

    def _load_sessions(self) -> Dict[str, Dict[str, float]]:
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

    def evaluate_tray(
        self,
        tray_id: str,
        mode: str,
        detections: List[RawDetection],
    ) -> Tuple[List[DishResult], float, float, float]:
        """
        Compute per-dish metrics and tray totals.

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

        if mode == "before":
            self._sessions[tray_id] = {name: det.area_ratio for name, det in merged.items()}
            self._save_sessions()

            dish_results: List[DishResult] = []
            for name, det in merged.items():
                rho, wh_per_g = self._dish_params(name)
                est_weight_g = round(det.area_ratio * rho, 2)
                est_energy_wh = round(est_weight_g * wh_per_g, 2)
                dish_results.append(
                    DishResult(
                        name=name,
                        confidence=round(det.confidence, 4),
                        area_ratio=round(det.area_ratio, 4),
                        leftover_ratio=0.0,
                        est_weight_g=est_weight_g,
                        est_energy_wh=est_energy_wh,
                    )
                )
            return dish_results, 0.0, 0.0, 0.0

        # mode == "after"
        before_areas = self._sessions.get(tray_id, {})
        dish_results = []
        total_before_area = 0.0
        total_after_area = 0.0
        total_leftover_g = 0.0
        total_wasted_energy_wh = 0.0

        for name, det in merged.items():
            rho, wh_per_g = self._dish_params(name)
            est_weight_g = round(det.area_ratio * rho, 2)
            est_energy_wh = round(est_weight_g * wh_per_g, 2)

            before_area = before_areas.get(name)
            if before_area and before_area > 0:
                leftover_ratio = min(1.0, det.area_ratio / before_area)
                total_before_area += before_area
                total_after_area += min(det.area_ratio, before_area)
            else:
                # Fallback if pre-meal capture was skipped: treat area_ratio relative to nominal 0.20 portion
                leftover_ratio = min(1.0, det.area_ratio / 0.20) if det.area_ratio > 0 else 0.0
                total_before_area += 0.20
                total_after_area += min(det.area_ratio, 0.20)

            total_leftover_g += est_weight_g
            total_wasted_energy_wh += est_energy_wh

            dish_results.append(
                DishResult(
                    name=name,
                    confidence=round(det.confidence, 4),
                    area_ratio=round(det.area_ratio, 4),
                    leftover_ratio=round(leftover_ratio, 4),
                    est_weight_g=est_weight_g,
                    est_energy_wh=est_energy_wh,
                )
            )

        # Account for dishes that were present before meal and completely finished (0 leftover)
        for name, before_area in before_areas.items():
            if name not in merged and before_area > 0:
                total_before_area += before_area

        overall_leftover_ratio = (
            round(min(1.0, total_after_area / total_before_area), 4)
            if total_before_area > 0
            else 0.0
        )

        return (
            dish_results,
            overall_leftover_ratio,
            round(total_leftover_g, 2),
            round(total_wasted_energy_wh, 2),
        )
