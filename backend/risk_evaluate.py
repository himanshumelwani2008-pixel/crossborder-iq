"""Measure the rules against the Data team's planted (synthetic) problems.

    python -m backend.risk_evaluate path/to/crossborder-iq-data

Read-only. Labels are used only here, to score
results after the engine has run.

A payment counts as "sent to review" when its score reaches the MEDIUM
threshold. Two stages are reported: ``pre_payment`` (no bank lines, no
settlement) and ``monitoring`` (after the fact, as of the last date in the
data).
"""

from __future__ import annotations

import csv
import sys
from collections import Counter
from datetime import datetime, time, timezone
from pathlib import Path

from backend.risk_engine import EngineSettings
from backend.risk_history import InMemoryAssessmentRepository
from backend.risk_service import RiskService
from backend.risk_sources import load_dataset

SETS = (
    ("07_synthetic_demo_data", "", "planted_problems.csv", "problem_type"),
    ("10_priority3_synthetic_data", "priority3_", "priority3_anomaly_labels.csv", "anomaly_type"),
)


def metrics(flagged: dict[str, bool], labels: dict[str, str]) -> dict:
    """Confusion counts and rates. ``labels`` holds only the planted payments."""
    tp = sum(f for p, f in flagged.items() if p in labels)
    fp = sum(f for p, f in flagged.items() if p not in labels)
    fn = sum(not f for p, f in flagged.items() if p in labels)
    tn = len(flagged) - tp - fp - fn
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    total = Counter(labels[p] for p in flagged if p in labels)
    caught = Counter(labels[p] for p, f in flagged.items() if f and p in labels)
    return {
        "TP": tp, "FP": fp, "FN": fn, "TN": tn,
        "precision": round(precision, 3), "recall": round(recall, 3), "f1": round(f1, 3),
        "review_rate": round((tp + fp) / len(flagged), 3) if flagged else 0.0,
        "by_type": {k: f"{caught[k]}/{total[k]}" for k in sorted(total)},
    }


def read_labels(path: Path, column: str) -> dict[str, str]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return {r["payment_id"]: r[column] for r in csv.DictReader(handle) if r[column] != "none"}


def evaluate_folder(folder: Path, prefix: str, labels_file: str, column: str,
                    settings: EngineSettings = EngineSettings()) -> dict:
    payments, reference = load_dataset(folder, prefix)
    everything = payments.list_payments()
    dates = [d for p in everything for d in (p.credited_date, p.sent_at and p.sent_at.date()) if d]
    end = datetime.combine(max(dates), time(), timezone.utc)
    labels = read_labels(folder / labels_file, column)
    result: dict = {"payments": len(everything), "planted": len(labels),
                    "load_warnings": len(reference.warnings())}
    for stage in ("pre_payment", "monitoring"):
        service = RiskService(payments, reference, InMemoryAssessmentRepository(),
                              settings=settings, clock=lambda: end)
        records = {p.payment_id: service.assess_payment(p, stage=stage) for p in everything}
        threshold = settings.scoring.medium_threshold
        flagged = {key: r.risk_score >= threshold for key, r in records.items()}
        summary = metrics(flagged, labels)
        fired: Counter = Counter()
        right: Counter = Counter()
        for key, record in records.items():
            for factor in record.risk_factors:
                fired[factor.code] += 1
                right[factor.code] += key in labels
        summary["factors_on_planted"] = {c: f"{right[c]}/{fired[c]}" for c in sorted(fired)}
        summary["confidence"] = dict(Counter(r.data_confidence for r in records.values()))
        if "duplicate" in labels.values():
            summary["duplicate_pairs_surfaced"] = duplicate_pairs(everything, labels, flagged)
        result[stage] = summary
    return result


def duplicate_pairs(payments, labels: dict[str, str], flagged: dict[str, bool]) -> str:
    """A pair counts if either the labelled payment or its twin was flagged."""
    groups: dict = {}
    for p in payments:
        groups.setdefault((p.supplier_id, p.amount, p.currency), []).append(p.payment_id)
    wanted = [g for g in groups.values()
              if len(g) > 1 and any(labels.get(i) == "duplicate" for i in g)]
    return f"{sum(any(flagged[i] for i in g) for g in wanted)}/{len(wanted)}"


def main(root: str) -> None:
    for name, prefix, labels, column in SETS:
        result = evaluate_folder(Path(root) / name, prefix, labels, column)
        print("==", name)
        for key, value in result.items():
            print(f"  {key}: {value}")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    main(sys.argv[1])
