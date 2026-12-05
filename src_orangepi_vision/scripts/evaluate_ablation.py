#!/usr/bin/env python3
"""
Edge-Only vs Cloud-Only vs Hybrid Latency & Accuracy Ablation Report Script.

Usage:
    python evaluate_ablation.py \
        --input ../data/ablation_runs.csv \
        --out-md ../data/ablation_report.md \
        --out-csv ../data/ablation_summary.csv
"""

from __future__ import annotations

import argparse
import csv
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List


def _percentile(sorted_vals: List[float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    k = (len(sorted_vals) - 1) * (pct / 100.0)
    lo = int(k)
    hi = min(lo + 1, len(sorted_vals) - 1)
    frac = k - lo
    return sorted_vals[lo] * (1.0 - frac) + sorted_vals[hi] * frac


def load_ablation_rows(csv_path: Path) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    with open(csv_path, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            if not row.get("strategy"):
                continue
            is_correct_raw = str(row.get("is_correct", "")).strip().lower()
            if is_correct_raw in ("1", "true", "yes"):
                is_correct = True
            elif is_correct_raw in ("0", "false", "no"):
                is_correct = False
            else:
                is_correct = None

            cloud_raw = str(row.get("cloud_called", "0")).strip().lower()
            cloud_called = cloud_raw in ("1", "true", "yes")

            rows.append(
                {
                    "strategy": row["strategy"].strip().lower(),
                    "mode": row.get("mode", "").strip().lower(),
                    "source": row.get("source", "").strip().lower(),
                    "inference_ms": float(row["inference_ms"]),
                    "top_confidence": float(row.get("top_confidence") or 0.0),
                    "cloud_called": cloud_called,
                    "is_correct": is_correct,
                }
            )
    return rows


def summarize_ablation(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    grouped: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for r in rows:
        grouped[r["strategy"]].append(r)

    order = ["edge_only", "cloud_only", "hybrid"]
    ordered_keys = [k for k in order if k in grouped] + [k for k in sorted(grouped) if k not in order]

    summary: List[Dict[str, Any]] = []
    for strategy in ordered_keys:
        items = grouped[strategy]
        n = len(items)
        latencies = sorted(x["inference_ms"] for x in items)
        mean_ms = sum(latencies) / n
        p50_ms = _percentile(latencies, 50)
        p95_ms = _percentile(latencies, 95)

        labeled = [x for x in items if x["is_correct"] is not None]
        acc_pct = (sum(1 for x in labeled if x["is_correct"]) / len(labeled) * 100.0) if labeled else None

        cloud_rate_pct = sum(1 for x in items if x["cloud_called"]) / n * 100.0
        cloud_savings_pct = round(100.0 - cloud_rate_pct, 2)

        summary.append(
            {
                "strategy": strategy,
                "n_runs": n,
                "mean_ms": round(mean_ms, 1),
                "p50_ms": round(p50_ms, 1),
                "p95_ms": round(p95_ms, 1),
                "accuracy_pct": round(acc_pct, 2) if acc_pct is not None else None,
                "cloud_call_rate_pct": round(cloud_rate_pct, 2),
                "cloud_savings_pct": cloud_savings_pct,
            }
        )
    return summary


def render_markdown_table(summary: List[Dict[str, Any]]) -> str:
    lines = [
        "# CanteenPulse Edge–Cloud Routing Ablation Summary",
        "",
        "| Strategy | $N$ | Mean Latency (ms) | P50 (ms) | P95 (ms) | Accuracy (%) | Cloud Call Rate (%) | Cloud Savings (%) |",
        "| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |",
    ]
    for row in summary:
        acc_str = f"{row['accuracy_pct']:.2f}%" if row["accuracy_pct"] is not None else "N/A"
        lines.append(
            f"| `{row['strategy']}` | {row['n_runs']} | {row['mean_ms']:.1f} | "
            f"{row['p50_ms']:.1f} | {row['p95_ms']:.1f} | {acc_str} | "
            f"{row['cloud_call_rate_pct']:.2f}% | {row['cloud_savings_pct']:.2f}% |"
        )
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate Edge-Only vs Cloud-Only vs Hybrid ablation report.")
    parser.add_argument("--input", required=True, type=Path, help="Path to ablation CSV log.")
    parser.add_argument("--out-md", type=Path, default=None, help="Optional output Markdown report path.")
    parser.add_argument("--out-csv", type=Path, default=None, help="Optional output summary CSV path.")
    args = parser.parse_args()

    rows = load_ablation_rows(args.input)
    summary = summarize_ablation(rows)
    md = render_markdown_table(summary)
    print(md)

    if args.out_md:
        args.out_md.parent.mkdir(parents=True, exist_ok=True)
        args.out_md.write_text(md, encoding="utf-8")

    if args.out_csv:
        args.out_csv.parent.mkdir(parents=True, exist_ok=True)
        with open(args.out_csv, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(
                f,
                fieldnames=[
                    "strategy",
                    "n_runs",
                    "mean_ms",
                    "p50_ms",
                    "p95_ms",
                    "accuracy_pct",
                    "cloud_call_rate_pct",
                    "cloud_savings_pct",
                ],
            )
            writer.writeheader()
            writer.writerows(summary)


if __name__ == "__main__":
    main()
