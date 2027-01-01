"""Payments created through POST /payments, stored in SQLite."""

import json
import logging
import re
import sqlite3
import unicodedata
import uuid
from datetime import datetime, timezone
from decimal import Decimal
from types import ModuleType
from typing import Any

from app import db
from app.loaders import priority3
from app.loaders.priority3 import IST
from app.schemas.canonical import HistoryEntry, Payment
from app.schemas.payment import PaymentCreate
from app.schemas.quotes import QuoteResponse
from app.services import quote_store, quotes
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


def _backend_policy() -> ModuleType:
    """Backend A's pricing policy module; it owns which currencies are priced."""
    try:
        from backend import provider_configs
    except ImportError as problem:
        raise quotes.QuoteError(503, "PRICING_UNAVAILABLE",
                                "Provider pricing is not available") from problem
    return provider_configs


def _rejected(problem: quote_store.QuoteRejected) -> quotes.QuoteError:
    return quotes.QuoteError(problem.status, problem.code, problem.message)


def _check_quote(saved: QuoteResponse, request: PaymentCreate) -> None:
    """Refuse a quote that does not match the request, has expired, or is no longer priced."""
    if request.quote_digest != saved.quote_digest:
        raise quotes.QuoteError(409, "QUOTE_MISMATCH",
                                "quote_digest does not match the saved quote")
    mismatched = [name for name, same in (
        ("invoice_id", request.invoice_id == saved.invoice_id),
        ("amount", Decimal(request.amount) == saved.amount),
        ("currency", request.currency == saved.currency)) if not same]
    if mismatched:
        raise quotes.QuoteError(409, "QUOTE_MISMATCH",
                                "Request does not match the quote: " + ", ".join(mismatched))
    if quote_store.now() >= datetime.fromisoformat(saved.expires_at):
        raise quotes.QuoteError(409, "QUOTE_EXPIRED", "The quote has expired; request a new one")
    policy = _backend_policy()
    still_priced = policy.pricing_approval(saved.currency)
    if still_priced != policy.PROJECT_SUPPORTED_UNCONFIRMED or saved.pricing_approval != still_priced:
        raise quotes.QuoteError(409, "QUOTE_UNAVAILABLE",
                                f"{saved.currency} pricing is not available any more")


_NOT_LIVE = (PaymentStatus.FAILED, PaymentStatus.RETURNED)
_DUPLICATE = "This invoice already has a payment that has not failed or returned"


def _priority3_id(invoice_id: str) -> str | None:
    """The Priority 3 spelling of an ID in that namespace, else None.

    Case, spaces, punctuation, invisible characters and full-width forms are ignored.
    """
    text = unicodedata.normalize("NFKC", invoice_id)
    compact = "".join(c for c in text if c.isalnum()).upper()
    return compact if re.fullmatch(r"P3INV[0-9]+", compact) else None


def _priority3_data() -> priority3.Dataset:
    try:
        dataset = priority3.current_dataset()
    except priority3.DataError:
        raise quotes.QuoteError(503, "DATA_ERROR", "Priority 3 data could not be read") from None
    if dataset is None:
        raise quotes.QuoteError(503, "DATA_UNAVAILABLE",
                                "Priority 3 data is needed to check this invoice")
    return dataset


def _priority3_identity(connection: sqlite3.Connection, saved: QuoteResponse,
                        claimed_supplier_id: str) -> tuple[str, str, str] | None:
    """Check a Priority 3 invoice against the Data files; return (invoice, supplier, name).

    None for any other invoice: there is no trusted source for it, and the unique
    index on invoice_id decides duplicates exactly as before. Call while holding
    the write lock, so two requests cannot both pass.
    """
    p3 = _priority3_id(saved.invoice_id)
    if p3 is None:
        return None
    dataset = _priority3_data()
    stored = connection.execute(
        "SELECT invoice_id FROM payments WHERE status NOT IN (?, ?)",
        tuple(s.value for s in _NOT_LIVE))
    if (any(_priority3_id(row[0]) == p3 for row in stored)
            or any(p.invoice_id == p3 and p.status not in _NOT_LIVE
                   for p in dataset.payments.values())):
        raise Conflict("DUPLICATE_PAYMENT", _DUPLICATE)
    if p3 not in dataset.invoices:
        raise quotes.QuoteError(422, "UNKNOWN_INVOICE",
                                "This invoice is not in the Priority 3 invoice file")
    invoice = dataset.invoices[p3]
    if claimed_supplier_id.strip().casefold() != invoice.supplier_id.casefold():
        raise Conflict("SUPPLIER_MISMATCH", "supplier_id is not this invoice's supplier")
    if saved.currency != invoice.currency:
        raise Conflict("INVOICE_CURRENCY_MISMATCH", "currency is not this invoice's currency")
    if saved.amount != invoice.amount:  # exact: 100.5 and 100.50 are equal
        raise Conflict("INVOICE_AMOUNT_MISMATCH", "amount is not this invoice's amount")
    return p3, invoice.supplier_id, invoice.supplier_name


def create(request: PaymentCreate) -> Payment:
    """Record a payment from the saved quote the caller names. Nothing is priced again.

    Raises QuoteError when the quote cannot be used, Conflict on a duplicate.
    """
    now = datetime.now(timezone.utc)
    payment_id = "PAY-" + uuid.uuid4().hex[:12].upper()
    reference = request.reference or "CBQ-" + uuid.uuid4().hex[:10].upper()
    try:
        with db.connect(write=True) as connection:
            saved = quote_store.load(connection, request.quote_id)
            _check_quote(saved, request)
            route = next((r for r in saved.quotes if r.provider_id == request.provider_id), None)
            if route is None:
                raise quotes.QuoteError(422, "UNKNOWN_PROVIDER", "provider_id is not in the quote")
            invoice_id, supplier_id, supplier_name = (
                _priority3_identity(connection, saved, request.supplier_id)
                or (saved.invoice_id, request.supplier_id, request.supplier_name))
            payment = Payment(
                payment_id=payment_id, source_generation="api",
                invoice_id=invoice_id, supplier_id=supplier_id,
                supplier_name=supplier_name, provider_id=route.provider_id,
                provider_name=route.provider_name, reference=reference,
                amount=saved.amount, currency=saved.currency,
                mid_market_rate=saved.fx.invoice_inr_rate,
                fx_markup_cost_inr=route.fx_markup_cost_inr,
                fees_incl_gst_inr=route.total_fee_cost_inr,
                total_cost_inr=route.total_additional_cost_inr,
                total_debit_inr=route.total_rupee_outlay,
                expected_debit_source="quote_synthetic_estimate",
                status=PaymentStatus.CREATED, sent_at=None, processing_start_date=None,
                credited_date=None, is_mock=True, pricing_approval=saved.pricing_approval,
                quote_id=saved.quote_id,
                history=[HistoryEntry(status=PaymentStatus.CREATED, changed_at=now,
                                      changed_on=now.astimezone(IST).date())],
            )
            connection.execute(
                "INSERT INTO payments VALUES (?, ?, ?, ?, ?, ?)",
                (payment_id, invoice_id, reference, payment.status.value,
                 request.beneficiary_account, payment.model_dump_json()))
            quote_store.mark_used(connection, saved.quote_id, payment_id)
    except quote_store.QuoteRejected as problem:
        raise _rejected(problem) from None
    except sqlite3.IntegrityError as problem:
        if "reference" in str(problem):
            raise Conflict("DUPLICATE_REFERENCE", "This reference is already used") from None
        raise Conflict("DUPLICATE_PAYMENT", _DUPLICATE) from None
    logger.info("payment created payment_id=%s quote_id=%s currency=%s",
                payment_id, saved.quote_id, saved.currency)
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
