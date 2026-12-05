"""Portion-aware recommendation engine driven by historical leftover ratios."""

from __future__ import annotations

from collections import defaultdict
from typing import Any, Dict, Iterable, List, Optional

try:
    from config.model import preference_system as _PREF_CFG
except Exception:
    _PREF_CFG = {}

DEFAULT_WASTE_THRESHOLD = float(_PREF_CFG.get("portion_waste_threshold", 0.25))


def compute_portion_advice(
    waste_history: Iterable[Dict[str, Any]],
    *,
    current_dishes: Optional[List[str]] = None,
    waste_threshold: float = DEFAULT_WASTE_THRESHOLD,
) -> Dict[str, Any]:
    """
    Analyze a diner's historical post-meal leftover records and produce portion-size guidance.

    Each item in `waste_history` may look like:
      {
        "overall_leftover_ratio": 0.32,
        "dishes": [
          {"name": "steamed_rice", "leftover_ratio": 0.40, "est_weight_g": 65.0, "est_energy_wh": 97.5}
        ]
      }
    """
    dish_ratios: Dict[str, List[float]] = defaultdict(list)
    dish_grams: Dict[str, List[float]] = defaultdict(list)
    dish_energy_wh: Dict[str, List[float]] = defaultdict(list)
    overall_ratios: List[float] = []

    for record in waste_history or []:
        if "overall_leftover_ratio" in record and record["overall_leftover_ratio"] is not None:
            overall_ratios.append(float(record["overall_leftover_ratio"]))
        for d in record.get("dishes", []):
            name = str(d.get("name", "")).strip().lower()
            if not name:
                continue
            if "leftover_ratio" in d and d["leftover_ratio"] is not None:
                dish_ratios[name].append(float(d["leftover_ratio"]))
            if "est_weight_g" in d and d["est_weight_g"] is not None:
                dish_grams[name].append(float(d["est_weight_g"]))
            if "est_energy_wh" in d and d["est_energy_wh"] is not None:
                dish_energy_wh[name].append(float(d["est_energy_wh"]))

    avg_overall = round(sum(overall_ratios) / len(overall_ratios), 4) if overall_ratios else 0.0

    # Target dishes to evaluate: current tray dishes if provided, else all observed dishes
    target_names = (
        [d.strip().lower() for d in current_dishes if d and d.strip()]
        if current_dishes
        else list(dish_ratios.keys())
    )

    per_dish_advice: List[Dict[str, Any]] = []
    est_save_g = 0.0
    est_save_wh = 0.0

    for name in target_names:
        ratios = dish_ratios.get(name, [])
        avg_r = round(sum(ratios) / len(ratios), 4) if ratios else 0.0
        avg_g = round(sum(dish_grams.get(name, [])) / len(dish_grams[name]), 1) if dish_grams.get(name) else 0.0
        avg_wh = (
            round(sum(dish_energy_wh.get(name, [])) / len(dish_energy_wh[name]), 1)
            if dish_energy_wh.get(name)
            else 0.0
        )

        if avg_r >= waste_threshold:
            recommended_portion = "small"
            reduction_pct = 30 if avg_r >= 0.40 else 20
            tip = f"Suggest small portion (-{reduction_pct}%) for {name} (avg leftover {int(avg_r * 100)}%)."
            est_save_g += avg_g
            est_save_wh += avg_wh
        elif avg_r >= waste_threshold * 0.6:
            recommended_portion = "regular_light"
            reduction_pct = 10
            tip = f"Slightly lighter scoop (-10%) recommended for {name}."
        else:
            recommended_portion = "regular"
            reduction_pct = 0
            tip = f"Regular portion fits well for {name}."

        per_dish_advice.append(
            {
                "dish": name,
                "avg_leftover_ratio": avg_r,
                "recommended_portion": recommended_portion,
                "suggested_reduction_pct": reduction_pct,
                "tip": tip,
            }
        )

    high_waste = [a for a in per_dish_advice if a["recommended_portion"] == "small"]
    if high_waste:
        dish_list = ", ".join(a["dish"] for a in high_waste)
        summary_tip = (
            f"Portion tip: consider a smaller serving for {dish_list} "
            f"(could save ~{round(est_save_g, 1)}g food / {round(est_save_wh, 1)} Wh embodied energy)."
        )
    elif avg_overall >= waste_threshold:
        summary_tip = (
            f"Portion tip: your recent average leftover rate is {int(avg_overall * 100)}%; "
            f"consider asking for a smaller staple portion today."
        )
    else:
        summary_tip = "Great plate-clearing habit! Standard portions look well matched to your appetite."

    return {
        "avg_overall_leftover_ratio": avg_overall,
        "waste_threshold": waste_threshold,
        "per_dish_advice": per_dish_advice,
        "estimated_saving_g": round(est_save_g, 1),
        "estimated_saving_wh": round(est_save_wh, 1),
        "summary_tip": summary_tip,
    }
