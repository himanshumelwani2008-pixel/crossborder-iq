"""Payments created through POST /payments, stored in SQLite."""

import json
import logging
import sqlite3
import uuid
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

from app import db
from app.loaders.priority3 import IST
from app.schemas.canonical import HistoryEntry, Payment
from app.schemas.payment import PaymentCreate
from app.schemas.quotes import QuoteRequest
from app.services import quotes
from app.services.tracking import PaymentStatus, change_status

logger = logging.getLogger(__name__)


class Conflict(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code, self.message = code, message


def _load(body: str) -> Payment:
    data = json.loads(body)
    data.pop("expected_debit_inr", None)  # computed from total_debit_inr
    return Payment.model_validate(data)


def create(request: PaymentCreate) -> Payment:
    """Price the invoice through the same gate as POST /quotes, then store it.

    Raises QuoteError when it cannot be priced, Conflict on a duplicate.
    """
    priced = quotes.quote(QuoteRequest(
        invoice_id=request.invoice_id, amount=request.amount, currency=request.currency))
    route = next((r for r in priced.quotes if r.provider_id == request.provider_id), None)
    if route is None:
        raise quotes.QuoteError(422, "UNKNOWN_PROVIDER", "provider_id is not in the quote")

    now = datetime.now(timezone.utc)
    payment_id = "PAY-" + uuid.uuid4().hex[:12].upper()
    reference = request.reference or "CBQ-" + uuid.uuid4().hex[:10].upper()
    payment = Payment(
        payment_id=payment_id, source_generation="api",
        invoice_id=request.invoice_id, supplier_id=request.supplier_id,
        supplier_name=request.supplier_name, provider_id=route.provider_id,
        provider_name=route.provider_name, reference=reference,
        amount=Decimal(request.amount), currency=request.currency,
        mid_market_rate=priced.fx.invoice_inr_rate,
        fx_markup_cost_inr=route.fx_markup_cost_inr,
        fees_incl_gst_inr=route.total_fee_cost_inr,
        total_cost_inr=route.total_additional_cost_inr,
        total_debit_inr=route.total_rupee_outlay,
        expected_debit_source="quote_synthetic_estimate",
        status=PaymentStatus.CREATED, sent_at=None, processing_start_date=None,
        credited_date=None, is_mock=True, pricing_approval=priced.pricing_approval,
        history=[HistoryEntry(status=PaymentStatus.CREATED, changed_at=now,
                              changed_on=now.astimezone(IST).date())],
    )
    try:
        with db.connect(write=True) as connection:
            connection.execute(
                "INSERT INTO payments VALUES (?, ?, ?, ?, ?, ?)",
                (payment_id, request.invoice_id, reference, payment.status.value,
                 request.beneficiary_account, payment.model_dump_json()))
    except sqlite3.IntegrityError as problem:
        if "reference" in str(problem):
            raise Conflict("DUPLICATE_REFERENCE", "This reference is already used") from None
        raise Conflict("DUPLICATE_PAYMENT",
                       "This invoice already has a payment that has not failed or returned") from None
    logger.info("payment created payment_id=%s currency=%s", payment_id, request.currency)
    return payment


def get(payment_id: str) -> Payment | None:
    with db.connect() as connection:
        row = connection.execute(
            "SELECT body FROM payments WHERE payment_id = ?", (payment_id,)).fetchone()
    return _load(row[0]) if row else None


def every() -> list[Payment]:
    with db.connect() as connection:
        rows = connection.execute("SELECT body FROM payments ORDER BY payment_id").fetchall()
    return [_load(row[0]) for row in rows]


def account(payment_id: str) -> str | None:
    with db.connect() as connection:
        row = connection.execute(
            "SELECT beneficiary_account FROM payments WHERE payment_id = ?",
            (payment_id,)).fetchone()
    return row[0] if row else None


def update_status(payment_id: str, new_status: PaymentStatus, reason: str | None) -> Payment | None:
    """Apply the tracking rules to a stored payment. None if it does not exist."""
    with db.connect(write=True) as connection:
        row = connection.execute(
            "SELECT body FROM payments WHERE payment_id = ?", (payment_id,)).fetchone()
        if row is None:
            return None
        payment = _load(row[0])
        working: dict[str, Any] = {"status": payment.status,
                   "history": [entry.model_dump() for entry in payment.history]}
        change_status(working, new_status, reason)  # raises and rolls back if refused
        event = working["history"][-1]
        event["changed_on"] = event["changed_at"].astimezone(IST).date()
        sent_at = payment.sent_at
        if new_status == PaymentStatus.INITIATED:
            sent_at = event["changed_at"].astimezone(IST)
        data = payment.model_dump(exclude={"expected_debit_inr"})
        data.update(status=new_status, sent_at=sent_at, history=working["history"])
        updated = Payment.model_validate(data)
        connection.execute(
            "UPDATE payments SET status = ?, body = ? WHERE payment_id = ?",
            (new_status.value, updated.model_dump_json(), payment_id))
    logger.info("payment status payment_id=%s status=%s", payment_id, new_status.value)
    return updated
