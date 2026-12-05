"""Unit tests for calibration MAE and edge-cloud ablation evaluation scripts."""

from __future__ import annotations

import csv
from pathlib import Path

from scripts.evaluate_ablation import load_ablation_rows, render_markdown_table, summarize_ablation
from scripts.evaluate_calibration import evaluate_calibration, load_calibration_rows, render_markdown_report


def test_evaluate_calibration_mae_and_report(tmp_path: Path):
    csv_path = tmp_path / "cal.csv"
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["sample_id", "tray_id", "dish_name", "phase", "mask_area_ratio", "scale_weight_g", "image_path", "notes"])
        writer.writerow(["S01", "T1", "steamed_rice", "before", "0.25", "210.0", "", ""])
        writer.writerow(["S02", "T1", "steamed_rice", "after", "0.10", "88.0", "", ""])
        writer.writerow(["S03", "T2", "braised_pork", "before", "0.18", "165.0", "", ""])
        writer.writerow(["S04", "T2", "braised_pork", "after", "0.06", "62.0", "", "sauce glare"])

    rows = load_calibration_rows(csv_path)
    result = evaluate_calibration(rows)
    assert result["total_samples"] == 4
    assert result["overall_mae_g"] < 10.0
    assert "steamed_rice" in result["fitted_rhos"]
    assert "braised_pork" in result["fitted_rhos"]

    md = render_markdown_report(result)
    assert "Per-Dish Calibration Summary" in md
    assert "sauce glare" in md


def test_evaluate_ablation_summary_and_savings(tmp_path: Path):
    csv_path = tmp_path / "ablation.csv"
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["run_id", "tray_id", "strategy", "mode", "source", "inference_ms", "top_confidence", "cloud_called", "is_correct", "notes"])
        writer.writerow([1, "T1", "edge_only", "after", "edge_npu", 42, 0.91, 0, 1, ""])
        writer.writerow([2, "T2", "edge_only", "after", "edge_npu", 45, 0.52, 0, 0, "new dish"])
        writer.writerow([3, "T1", "cloud_only", "after", "cloud_vlm", 1450, 0.96, 1, 1, ""])
        writer.writerow([4, "T2", "cloud_only", "after", "cloud_vlm", 1620, 0.95, 1, 1, ""])
        writer.writerow([5, "T1", "hybrid", "after", "edge_npu", 43, 0.91, 0, 1, ""])
        writer.writerow([6, "T2", "hybrid", "after", "cloud_vlm", 1510, 0.94, 1, 1, "routed"])
        writer.writerow([7, "T3", "hybrid", "after", "edge_npu", 40, 0.93, 0, 1, ""])
        writer.writerow([8, "T4", "hybrid", "after", "edge_npu", 44, 0.89, 0, 1, ""])

    rows = load_ablation_rows(csv_path)
    summary = summarize_ablation(rows)
    by_strat = {s["strategy"]: s for s in summary}

    assert by_strat["edge_only"]["accuracy_pct"] == 50.0
    assert by_strat["cloud_only"]["cloud_call_rate_pct"] == 100.0
    assert by_strat["hybrid"]["accuracy_pct"] == 100.0
    assert by_strat["hybrid"]["cloud_savings_pct"] == 75.0
    assert by_strat["hybrid"]["mean_ms"] < by_strat["cloud_only"]["mean_ms"]

    md = render_markdown_table(summary)
    assert "Cloud Savings (%)" in md
    assert "`hybrid`" in md
