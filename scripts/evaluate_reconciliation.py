"""Score reconciliation against the Data team's SYNTHETIC demo set.

Usage: python -m scripts.evaluate_reconciliation PATH_TO/07_synthetic_demo_data
The answer key is used only for scoring, never for matching.
"""

import csv
import sys
from collections import Counter
from datetime import date
from decimal import Decimal
from pathlib import Path

from app.services.reconciliation import PaymentRecord, Settings, reconcile


def rows(folder, name):
    with (folder / name).open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def main(folder):
    names = {s["supplier_id"]: s["name"] for s in rows(folder, "suppliers.csv")}
    payments = [
        PaymentRecord(
            p["payment_id"],
            {"credited": "COMPLETED", "processing": "PROCESSING"}[p["status"]],
            p["reference"], names[p["supplier_id"]], Decimal(p["total_debit_inr"]),
            date.fromisoformat(p["sent_at_ist"][:10]),
        )
        for p in rows(folder, "payments.csv")
    ]
    bank = [{**r, "bank_line_id": r["line_id"]} for r in rows(folder, "bank_statement.csv")]
    key = {r["line_id"]: r for r in rows(folder, "bank_statement_answer_key.csv")}

    profiles = {
        "DEFAULT (0.1% tolerance, reference required)": Settings(),
        "LOOSER (2% tolerance, no-reference matching on)": Settings(
            amount_tolerance_rate=Decimal("0.02"), auto_match_without_reference=True),
    }
    for title, settings in profiles.items():
        table = Counter()
        wrong = 0
        for r in reconcile(payments, bank, settings):
            if r["bank_line_id"] is None:
                continue
            truth = key[r["bank_line_id"]]
            got = "unmatched" if r["result"] == "unmatched_bank_transaction" else r["result"]
            table[(truth["expected_result"], got)] += 1
            if got == "matched" and r["payment_id"] != truth["payment_id"]:
                wrong += 1
        agree = sum(n for (expected, got), n in table.items() if expected == got)
        print(f"\n{title}\n  bank lines: {len(bank)}, same label as answer key: {agree}")
        print(f"  matched to the WRONG payment: {wrong}")
        for (expected, got), n in sorted(table.items()):
            print(f"  expected {expected:<13} got {got:<13} {n}")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
