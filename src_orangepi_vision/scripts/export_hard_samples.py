"""Analyze active-learning hard samples collected from cloud VLM fallbacks and export fine-tuning manifests.

Usage:
    python scripts/export_hard_samples.py \
        --input-dir data/hard_samples \
        --output-dir data/hard_samples/exports \
        --min-confidence 0.70
"""

from __future__ import annotations

import argparse
import csv
import json
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Tuple


def load_hard_samples(hard_samples_dir: Path) -> List[Dict[str, Any]]:
    """Load all structured hard-sample records from `labels/*.json` (or `manifest.jsonl` fallback)."""
    labels_dir = hard_samples_dir / "labels"
    records: List[Dict[str, Any]] = []

    if labels_dir.is_dir():
        for path in sorted(labels_dir.glob("*.json")):
            try:
                records.append(json.loads(path.read_text(encoding="utf-8")))
            except Exception:
                continue
        return records

    manifest_path = hard_samples_dir / "manifest.jsonl"
    if manifest_path.is_file():
        for line in manifest_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                records.append(json.loads(line))
            except Exception:
                continue
    return records


def summarize_hard_samples(
    samples: List[Dict[str, Any]],
    *,
    hard_samples_dir: Path | None = None,
    min_confidence: float = 0.0,
) -> Dict[str, Any]:
    """Compute class distribution, trigger breakdown, and fine-tuning eligibility statistics."""
    by_mode: Counter[str] = Counter()
    by_trigger: Counter[str] = Counter()
    cloud_dish_counts: Counter[str] = Counter()
    edge_to_cloud_pairs: Counter[str] = Counter()

    eligible_samples = 0
    missing_images = 0

    for rec in samples:
        by_mode[str(rec.get("mode", "unknown"))] += 1
        by_trigger[str(rec.get("trigger_reason", "unknown"))] += 1

        img_rel = rec.get("image_file")
        if not img_rel:
            missing_images += 1
        elif hard_samples_dir is not None and not (hard_samples_dir / img_rel).is_file():
            missing_images += 1

        edge_dets = rec.get("edge_detections", []) or []
        cloud_dets = rec.get("cloud_detections", []) or []

        edge_top = (
            max(edge_dets, key=lambda d: float(d.get("confidence", 0.0))).get("name", "none")
            if edge_dets
            else "none"
        )
        qualified_cloud = [
            d for d in cloud_dets if float(d.get("confidence", 0.0)) >= min_confidence
        ]
        if qualified_cloud and img_rel:
            eligible_samples += 1

        for cd in cloud_dets:
            cname = str(cd.get("name", "unknown"))
            cloud_dish_counts[cname] += 1
            if cname != edge_top:
                edge_to_cloud_pairs[f"{edge_top} -> {cname}"] += 1

    return {
        "total_samples": len(samples),
        "eligible_for_finetune": eligible_samples,
        "min_confidence": min_confidence,
        "missing_images": missing_images,
        "by_mode": dict(sorted(by_mode.items())),
        "by_trigger_reason": dict(sorted(by_trigger.items())),
        "cloud_dish_counts": dict(cloud_dish_counts.most_common()),
        "edge_to_cloud_transitions": dict(edge_to_cloud_pairs.most_common(15)),
    }


def render_summary_markdown(summary: Dict[str, Any]) -> str:
    """Format hard-sample queue distribution as a concise Markdown report."""
    lines = [
        "# CanteenPulse Active-Learning Hard-Sample Summary",
        "",
        f"- **Total hard samples collected**: `{summary['total_samples']}`",
        f"- **Eligible for fine-tuning** (image present & cloud conf >= `{summary['min_confidence']:.2f}`): `{summary['eligible_for_finetune']}`",
        f"- **Samples missing image file**: `{summary['missing_images']}`",
        "",
        "## Breakdown by Trigger Reason",
        "| Trigger Reason | Count |",
        "| :--- | ---: |",
    ]
    if summary["by_trigger_reason"]:
        for reason, cnt in summary["by_trigger_reason"].items():
            lines.append(f"| `{reason}` | {cnt} |")
    else:
        lines.append("| *(none)* | 0 |")

    lines.extend(
        [
            "",
            "## Cloud Dish Label Distribution",
            "| Dish Name | Occurrences |",
            "| :--- | ---: |",
        ]
    )
    if summary["cloud_dish_counts"]:
        for dish, cnt in summary["cloud_dish_counts"].items():
            lines.append(f"| `{dish}` | {cnt} |")
    else:
        lines.append("| *(none)* | 0 |")

    if summary["edge_to_cloud_transitions"]:
        lines.extend(
            [
                "",
                "## Top Edge -> Cloud Corrections",
                "| Transition | Count |",
                "| :--- | ---: |",
            ]
        )
        for pair, cnt in summary["edge_to_cloud_transitions"].items():
            lines.append(f"| `{pair}` | {cnt} |")

    return "\n".join(lines) + "\n"


def export_finetune_manifest(
    samples: List[Dict[str, Any]],
    *,
    hard_samples_dir: Path,
    output_dir: Path,
    min_confidence: float = 0.70,
) -> Tuple[Path, Path, Path]:
    """Export fine-tuning manifest (JSON + CSV) and Markdown summary report."""
    output_dir.mkdir(parents=True, exist_ok=True)
    summary = summarize_hard_samples(
        samples,
        hard_samples_dir=hard_samples_dir,
        min_confidence=min_confidence,
    )

    manifest_items: List[Dict[str, Any]] = []
    for rec in samples:
        img_rel = rec.get("image_file")
        if not img_rel:
            continue
        img_abs = hard_samples_dir / img_rel
        cloud_dets = [
            d
            for d in (rec.get("cloud_detections", []) or [])
            if float(d.get("confidence", 0.0)) >= min_confidence
        ]
        if not cloud_dets:
            continue

        edge_dets = rec.get("edge_detections", []) or []
        edge_top_conf = max((float(d.get("confidence", 0.0)) for d in edge_dets), default=0.0)
        avg_cloud_conf = sum(float(d.get("confidence", 0.0)) for d in cloud_dets) / len(cloud_dets)

        manifest_items.append(
            {
                "sample_id": rec.get("sample_id"),
                "timestamp_utc": rec.get("timestamp_utc"),
                "tray_id": rec.get("tray_id"),
                "mode": rec.get("mode"),
                "trigger_reason": rec.get("trigger_reason"),
                "image_path": str(img_abs),
                "image_exists": img_abs.is_file(),
                "dishes": [d["name"] for d in cloud_dets],
                "cloud_detections": cloud_dets,
                "edge_top_confidence": round(edge_top_conf, 4),
                "avg_cloud_confidence": round(avg_cloud_conf, 4),
                "review_status": "pending_mask_annotation",
            }
        )

    json_path = output_dir / "finetune_manifest.json"
    json_path.write_text(
        json.dumps({"summary": summary, "items": manifest_items}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    csv_path = output_dir / "finetune_manifest.csv"
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(
            [
                "sample_id",
                "tray_id",
                "mode",
                "trigger_reason",
                "image_path",
                "dishes",
                "edge_top_confidence",
                "avg_cloud_confidence",
                "review_status",
            ]
        )
        for item in manifest_items:
            writer.writerow(
                [
                    item["sample_id"],
                    item["tray_id"],
                    item["mode"],
                    item["trigger_reason"],
                    item["image_path"],
                    ";".join(item["dishes"]),
                    item["edge_top_confidence"],
                    item["avg_cloud_confidence"],
                    item["review_status"],
                ]
            )

    md_path = output_dir / "hard_samples_summary.md"
    md_path.write_text(render_summary_markdown(summary), encoding="utf-8")
    return json_path, csv_path, md_path


def main() -> None:
    service_root = Path(__file__).resolve().parent.parent
    parser = argparse.ArgumentParser(description="Summarize and export active-learning hard samples.")
    parser.add_argument(
        "--input-dir",
        type=Path,
        default=service_root / "data" / "hard_samples",
        help="Hard samples directory (default: data/hard_samples)",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=service_root / "data" / "hard_samples" / "exports",
        help="Output directory for fine-tuning manifests and summary",
    )
    parser.add_argument(
        "--min-confidence",
        type=float,
        default=0.70,
        help="Minimum cloud VLM confidence to include a label in the fine-tune manifest",
    )
    args = parser.parse_args()

    samples = load_hard_samples(args.input_dir)
    summary = summarize_hard_samples(
        samples,
        hard_samples_dir=args.input_dir,
        min_confidence=args.min_confidence,
    )
    print(render_summary_markdown(summary))
    json_path, csv_path, md_path = export_finetune_manifest(
        samples,
        hard_samples_dir=args.input_dir,
        output_dir=args.output_dir,
        min_confidence=args.min_confidence,
    )
    print(f"Exported JSON manifest: {json_path}")
    print(f"Exported CSV manifest:  {csv_path}")
    print(f"Exported summary MD:    {md_path}")


if __name__ == "__main__":
    main()
