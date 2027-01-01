"""Bank facts for risk checks, taken from Backend C's reconciliation.

Backend C is the only matcher. This module never compares amounts, dates or
references itself: it reads C's saved result over HTTP or, for offline CSV
datasets, calls C's own rule function. Decisions are read from the structured
``result``, ``method`` and ``problems[].code`` fields, never from prose.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any, Mapping, Optional

from app.services.reconciliation import PaymentRecord, reconcile
from backend.risk_records import BankLine, PaymentData

_STATUS = {"credited": "COMPLETED", "processing": "PROCESSING"}


@dataclass(frozen=True)
class Reconciliation:
    """What one reconciliation run concluded about one payment."""

    run_id: str
    rules_version: str
    statement_from: Optional[date]
    statement_to: Optional[date]
    confirmed: tuple[Mapping[str, Any], ...] = ()
    unmatched: tuple[Mapping[str, Any], ...] = ()
    candidates: tuple[Mapping[str, Any], ...] = ()


_EXPECTED = {"confirmed": "matched", "unmatched": "unmatched_payment",
             "candidates": "needs_review"}


def from_view(view: Mapping[str, Any], payment_id: str) -> Reconciliation:
    """Parse C's ``reconciliation`` object. Raises KeyError/TypeError/ValueError."""
    def day(value: Any) -> Optional[date]:
        return date.fromisoformat(value) if value else None

    groups = {}
    for name, expected in _EXPECTED.items():
        items = tuple(view[name])
        for item in items:
            item["method"], [p["code"] for p in item["problems"]]
            if item["result"] != expected:
                raise ValueError(f"{name} holds a result other than {expected}")
            about_us = (payment_id in item["candidate_payment_ids"] if name == "candidates"
                        else item["payment_id"] == payment_id)
            if not about_us:
                raise ValueError(f"{name} holds another payment's result")
        groups[name] = items
    return Reconciliation(
        str(view["run_id"]), str(view["rules_version"]),
        day(view["statement_from"]), day(view["statement_to"]), **groups)


def reconcile_locally(
    payments: tuple[PaymentData, ...],
    lines: tuple[BankLine, ...],
    supplier_names: Mapping[str, Optional[str]],
) -> dict[str, Reconciliation]:
    """Offline use only: run Backend C's rules over a CSV dataset."""
    records = [
        PaymentRecord(
            payment_id=p.payment_id,
            status=_STATUS.get((p.status or "").casefold(), (p.status or "").upper()),
            reference=p.reference,
            supplier_name=supplier_names.get(p.supplier_id),
            expected_debit_inr=p.total_debit_inr,
            initiated_on=p.sent_at.date() if p.sent_at else None,
        )
        for p in payments
    ]
    results = reconcile(records, [
        {"bank_line_id": l.line_id, "value_date": l.value_date.isoformat(),
         "debit_inr": l.debit_inr, "reference": l.reference,
         "description": l.description, "currency": l.currency}
        for l in lines
    ])
    days = [l.value_date for l in lines]
    found: dict[str, dict[str, list]] = {
        p.payment_id: {"confirmed": [], "unmatched": [], "candidates": []} for p in payments}
    for item in results:
        if item["result"] == "matched":
            found[item["payment_id"]]["confirmed"].append(item)
        elif item["result"] == "unmatched_payment":
            found[item["payment_id"]]["unmatched"].append(item)
        elif item["result"] == "needs_review":
            for payment_id in item["candidate_payment_ids"]:
                found[payment_id]["candidates"].append(item)
    from app.services.reconciliation import RULES_VERSION
    return {
        payment_id: Reconciliation(
            "local", RULES_VERSION,
            min(days) if days else None, max(days) if days else None,
            **{name: tuple(items) for name, items in groups.items()})
        for payment_id, groups in found.items()
    }
