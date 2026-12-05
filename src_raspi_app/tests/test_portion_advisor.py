"""Unit tests for portion-aware recommendation logic."""

from __future__ import annotations

from pipeline.portion_advisor import compute_portion_advice


def test_portion_advice_recommends_small_for_high_waste_dish():
    history = [
        {
            "overall_leftover_ratio": 0.34,
            "dishes": [
                {"name": "steamed_rice", "leftover_ratio": 0.42, "est_weight_g": 80.0, "est_energy_wh": 120.0},
                {"name": "braised_pork", "leftover_ratio": 0.10, "est_weight_g": 15.0, "est_energy_wh": 63.0},
            ],
        },
        {
            "overall_leftover_ratio": 0.30,
            "dishes": [
                {"name": "steamed_rice", "leftover_ratio": 0.38, "est_weight_g": 70.0, "est_energy_wh": 105.0},
                {"name": "braised_pork", "leftover_ratio": 0.12, "est_weight_g": 18.0, "est_energy_wh": 75.6},
            ],
        },
    ]

    advice = compute_portion_advice(history, current_dishes=["steamed_rice", "braised_pork"])
    by_dish = {item["dish"]: item for item in advice["per_dish_advice"]}

    assert by_dish["steamed_rice"]["recommended_portion"] == "small"
    assert by_dish["steamed_rice"]["suggested_reduction_pct"] == 30
    assert by_dish["braised_pork"]["recommended_portion"] == "regular"
    assert advice["estimated_saving_g"] == 75.0
    assert advice["estimated_saving_wh"] == 112.5
    assert "steamed_rice" in advice["summary_tip"]


def test_portion_advice_clean_plate_diner():
    history = [
        {
            "overall_leftover_ratio": 0.05,
            "dishes": [{"name": "stir_fried_greens", "leftover_ratio": 0.05, "est_weight_g": 5.0, "est_energy_wh": 5.5}],
        }
    ]
    advice = compute_portion_advice(history, current_dishes=["stir_fried_greens"])
    assert advice["per_dish_advice"][0]["recommended_portion"] == "regular"
    assert "Great plate-clearing habit" in advice["summary_tip"]
