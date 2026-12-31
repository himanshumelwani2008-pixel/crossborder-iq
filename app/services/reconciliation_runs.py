"""Run the reconciliation rules and keep every run in SQLite."""

import json
import logging
import uuid
from collections import Counter
from datetime import datetime, timezone
from typing import Any

from app import db
from app.loaders import priority3
from app.schemas.canonical import Payment
from app.services import payment_repository
from app.services.payment_records import current_records
from app.services.reconciliation import (
    RULES_VERSION, PaymentRecord, parse_date, reconcile)

logger = logging.getLogger(__name__)

RESULT_TYPES = ["matched", "needs_review", "unmatched_payment", "unmatched_bank_transaction"]


class SourceUnavailable(Exception):
    """The requested payment source is not set up."""


def _record(payment: Payment) -> PaymentRecord:
    initiated = next(
        (e.changed_on for e in payment.history if e.status.value == "INITIATED"), None)
    return PaymentRecord(
        payment_id=payment.payment_id, status=payment.status.value,
        reference=payment.reference, supplier_name=payment.supplier_name,
        expected_debit_inr=payment.total_debit_inr, initiated_on=initiated)


def records(source: str) -> list[PaymentRecord]:
    if source == "mock":
        return [PaymentRecord(**{**vars(r), "payment_id": str(r.payment_id)})
                for r in current_records()]
    if source == "api":
        return [_record(p) for p in payment_repository.every()]
    dataset = priority3.current_dataset()
    if dataset is None:
        raise SourceUnavailable("Priority 3 data is not set up")
    return [_record(dataset.payments[key]) for key in sorted(dataset.payments)]


def create(source: str, transactions: list[dict[str, Any]]) -> dict[str, Any]:
    payments = records(source)
    results = reconcile(payments, transactions)
    days = [day for day, _ in (parse_date(t.get("value_date")) for t in transactions) if day]
    counts = Counter(r["result"] for r in results)
    run = {
        "run_id": "RUN-" + uuid.uuid4().hex[:16].upper(),
        "created_at": datetime.now(timezone.utc).isoformat(),
        "rules_version": RULES_VERSION,
        "payment_source": source,
        "statement_from": min(days).isoformat() if days else None,
        "statement_to": max(days).isoformat() if days else None,
        "is_mock": True,
        "thresholds_are_provisional": True,
        "summary": {name: counts[name] for name in RESULT_TYPES},
        "results": results,
    }
    body = json.dumps(run, default=str)  # Decimal amounts are kept as text
    with db.connect(write=True) as connection:
        seq = connection.execute(
            "INSERT INTO reconciliation_runs (run_id, body) VALUES (?, ?)",
            (run["run_id"], body)).lastrowid
        connection.executemany(
            "INSERT INTO run_payments (seq, payment_id) VALUES (?, ?)",
            [(seq, str(p.payment_id)) for p in payments])
    logger.info("reconciliation run run_id=%s payments=%d lines=%d",
                run["run_id"], len(payments), len(transactions))
    return json.loads(body)


def get(run_id: str) -> dict[str, Any] | None:
    with db.connect() as connection:
        row = connection.execute(
            "SELECT body FROM reconciliation_runs WHERE run_id = ?", (run_id,)).fetchone()
    found: dict[str, Any] | None = json.loads(row[0]) if row else None
    return found


def latest_for(payment_id: str) -> dict[str, Any] | None:
    """The newest run that looked at this payment, cut down to that payment."""
    with db.connect() as connection:
        row = connection.execute(
            "SELECT r.body FROM run_payments p JOIN reconciliation_runs r ON r.seq = p.seq "
            "WHERE p.payment_id = ? ORDER BY p.seq DESC LIMIT 1", (payment_id,)).fetchone()
    if row is None:
        return None
    run = json.loads(row[0])
    view = {k: run[k] for k in (
        "run_id", "created_at", "rules_version", "statement_from", "statement_to")}
    results = run["results"]
    view["confirmed"] = [r for r in results
                         if r["result"] == "matched" and r["payment_id"] == payment_id]
    view["unmatched"] = [r for r in results
                         if r["result"] == "unmatched_payment" and r["payment_id"] == payment_id]
    view["candidates"] = [r for r in results
                          if r["result"] == "needs_review"
                          and payment_id in r["candidate_payment_ids"]]
    return view
