#!/usr/bin/env python3
"""
Cross-Modal Calibration & MAE Evaluation Script (Vision Mask Area -> Scale Weight -> Embodied Energy).

Usage:
    python evaluate_calibration.py \
        --input ../data/calibration_template.csv \
        --dishes-yaml ../config/dishes_lca.yaml \
        --out-md ../data/calibration_mae_report.md \
        --out-csv ../data/calibration_mae_summary.csv \
        [--update-yaml]
"""

from __future__ import annotations

import argparse
import csv
import math
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional

import yaml


def load_calibration_rows(csv_path: Path) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    with open(csv_path, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            if not row.get("dish_name"):
                continue
            rows.append(
                {
                    "sample_id": row.get("sample_id", "").strip(),
                    "tray_id": row.get("tray_id", "").strip(),
                    "dish_name": row["dish_name"].strip().lower().replace(" ", "_"),
                    "phase": row.get("phase", "after").strip().lower(),
                    "mask_area_ratio": float(row["mask_area_ratio"]),
                    "scale_weight_g": float(row["scale_weight_g"]),
                    "notes": row.get("notes", "").strip(),
                }
            )
    return rows


def fit_rho_origin(samples: List[Dict[str, Any]]) -> float:
    """Fit W = rho * A via origin-constrained least squares: rho = sum(A*W) / sum(A^2)."""
    num = sum(s["mask_area_ratio"] * s["scale_weight_g"] for s in samples)
    den = sum(s["mask_area_ratio"] ** 2 for s in samples)
    return round(num / den, 2) if den > 1e-12 else 0.0


def evaluate_calibration(
    rows: List[Dict[str, Any]],
    dishes_cfg: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Fit per-dish surface density rho_i and compute MAE (g), RMSE (g), MAPE (%),
    plus worst failure cases for the Interim Report.
    """
    grouped: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for r in rows:
        grouped[r["dish_name"]].append(r)

    dishes_meta = (dishes_cfg or {}).get("dishes", {})
    default_energy = float((dishes_cfg or {}).get("default_dish", {}).get("energy_wh_per_g", 2.2))

    per_dish_summary: List[Dict[str, Any]] = []
    sample_errors: List[Dict[str, Any]] = []
    fitted_rhos: Dict[str, float] = {}

    for dish_name, samples in sorted(grouped.items()):
        rho = fit_rho_origin(samples)
        fitted_rhos[dish_name] = rho
        wh_per_g = float(dishes_meta.get(dish_name, {}).get("energy_wh_per_g", default_energy))

        abs_errs: List[float] = []
        sq_errs: List[float] = []
        pct_errs: List[float] = []

        for s in samples:
            pred_g = rho * s["mask_area_ratio"]
            gt_g = s["scale_weight_g"]
            abs_err = abs(pred_g - gt_g)
            abs_errs.append(abs_err)
            sq_errs.append((pred_g - gt_g) ** 2)
            if gt_g > 1e-6:
                pct_errs.append(abs_err / gt_g * 100.0)

            sample_errors.append(
                {
                    "sample_id": s["sample_id"],
                    "tray_id": s["tray_id"],
                    "dish_name": dish_name,
                    "phase": s["phase"],
                    "gt_weight_g": round(gt_g, 2),
                    "pred_weight_g": round(pred_g, 2),
                    "abs_err_g": round(abs_err, 2),
                    "energy_err_wh": round(abs_err * wh_per_g, 2),
                    "notes": s["notes"],
                }
            )

        n = len(samples)
        mae = sum(abs_errs) / n
        rmse = math.sqrt(sum(sq_errs) / n)
        mape = sum(pct_errs) / len(pct_errs) if pct_errs else 0.0

        per_dish_summary.append(
            {
                "dish_name": dish_name,
                "n_samples": n,
                "fitted_rho": rho,
                "mae_g": round(mae, 2),
                "rmse_g": round(rmse, 2),
                "mape_pct": round(mape, 2),
                "energy_mae_wh": round(mae * wh_per_g, 2),
            }
        )

    total_n = len(sample_errors)
    overall_mae = round(sum(e["abs_err_g"] for e in sample_errors) / total_n, 2) if total_n else 0.0
    overall_rmse = (
        round(math.sqrt(sum((e["pred_weight_g"] - e["gt_weight_g"]) ** 2 for e in sample_errors) / total_n), 2)
        if total_n
        else 0.0
    )
    overall_energy_mae = (
        round(sum(e["energy_err_wh"] for e in sample_errors) / total_n, 2) if total_n else 0.0
    )

    worst_cases = sorted(sample_errors, key=lambda x: x["abs_err_g"], reverse=True)[:3]

    return {
        "total_samples": total_n,
        "overall_mae_g": overall_mae,
        "overall_rmse_g": overall_rmse,
        "overall_energy_mae_wh": overall_energy_mae,
        "per_dish": per_dish_summary,
        "fitted_rhos": fitted_rhos,
        "worst_cases": worst_cases,
    }


def render_markdown_report(result: Dict[str, Any]) -> str:
    lines = [
        "# CanteenPulse Cross-Modal Calibration & MAE Report",
        "",
        f"- **Total samples ($N$)**: {result['total_samples']}",
        f"- **Overall Weight MAE**: **{result['overall_mae_g']:.2f} g** (RMSE: {result['overall_rmse_g']:.2f} g)",
        f"- **Overall Embodied Energy MAE**: **{result['overall_energy_mae_wh']:.2f} Wh**",
        "",
        "## Per-Dish Calibration Summary",
        "",
        "| Dish | $N$ | Fitted $\\rho_i$ (g / full tray) | MAE (g) | RMSE (g) | MAPE (%) | Energy MAE (Wh) |",
        "| :--- | :---: | :---: | :---: | :---: | :---: | :---: |",
    ]
    for row in result["per_dish"]:
        lines.append(
            f"| `{row['dish_name']}` | {row['n_samples']} | {row['fitted_rho']:.2f} | "
            f"{row['mae_g']:.2f} | {row['rmse_g']:.2f} | {row['mape_pct']:.2f}% | {row['energy_mae_wh']:.2f} |"
        )

    if result["worst_cases"]:
        lines += [
            "",
            "## Top Failure / High-Error Cases (for Interim Report Analysis)",
            "",
            "| Sample ID | Dish | Phase | Scale GT (g) | Vision Est (g) | Abs Error (g) | Notes |",
            "| :--- | :--- | :---: | :---: | :---: | :---: | :--- |",
        ]
        for w in result["worst_cases"]:
            lines.append(
                f"| `{w['sample_id']}` | `{w['dish_name']}` | {w['phase']} | "
                f"{w['gt_weight_g']:.2f} | {w['pred_weight_g']:.2f} | {w['abs_err_g']:.2f} | {w['notes']} |"
            )

    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description="Fit dish surface density rho_i and generate MAE report.")
    parser.add_argument("--input", required=True, type=Path, help="Path to calibration CSV file.")
    parser.add_argument("--dishes-yaml", type=Path, default=None, help="Path to dishes_lca.yaml.")
    parser.add_argument("--out-md", type=Path, default=None, help="Optional output Markdown report path.")
    parser.add_argument("--out-csv", type=Path, default=None, help="Optional output summary CSV path.")
    parser.add_argument("--update-yaml", action="store_true", help="Write fitted rho_i back to dishes_lca.yaml.")
    args = parser.parse_args()

    dishes_cfg = None
    if args.dishes_yaml and args.dishes_yaml.exists():
        with open(args.dishes_yaml, "r", encoding="utf-8") as f:
            dishes_cfg = yaml.safe_load(f) or {}

    rows = load_calibration_rows(args.input)
    result = evaluate_calibration(rows, dishes_cfg=dishes_cfg)
    md = render_markdown_report(result)
    print(md)

    if args.out_md:
        args.out_md.parent.mkdir(parents=True, exist_ok=True)
        args.out_md.write_text(md, encoding="utf-8")

    if args.out_csv:
        args.out_csv.parent.mkdir(parents=True, exist_ok=True)
        with open(args.out_csv, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(
                f,
                fieldnames=["dish_name", "n_samples", "fitted_rho", "mae_g", "rmse_g", "mape_pct", "energy_mae_wh"],
            )
            writer.writeheader()
            writer.writerows(result["per_dish"])

    if args.update_yaml and args.dishes_yaml and dishes_cfg is not None:
        dishes_section = dishes_cfg.setdefault("dishes", {})
        for dish_name, rho in result["fitted_rhos"].items():
            if dish_name in dishes_section:
                dishes_section[dish_name]["rho_g_per_full_tray_ratio"] = rho
        with open(args.dishes_yaml, "w", encoding="utf-8") as f:
            yaml.safe_dump(dishes_cfg, f, allow_unicode=True, sort_keys=False)


if __name__ == "__main__":
    main()
