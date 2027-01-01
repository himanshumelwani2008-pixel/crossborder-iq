"""Input records for the Backend B risk engine.

These are read-only *views* of records owned by others: payments belong to
Backend C; supplier, invoice and bank-statement data are supplied by the
Data team. Backend B never creates or changes them.

Invoices reuse ``backend.risk_models.InvoiceRecord``.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Optional

IST = timezone(timedelta(hours=5, minutes=30))


def _require_id(value: object, name: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} is required.")


def _require_currency(value: object) -> None:
    if not (
        isinstance(value, str) and len(value) == 3 and value.isascii()
        and value.isalpha() and value.isupper()
    ):
        raise ValueError("currency must be a three-letter uppercase code.")


def _require_amount(value: object, name: str, allow_zero: bool = False) -> None:
    if not isinstance(value, Decimal) or not value.is_finite():
        raise ValueError(f"{name} must be a finite Decimal.")
    if value < 0 or (value == 0 and not allow_zero):
        raise ValueError(f"{name} must be {'zero or more' if allow_zero else 'above zero'}.")


def _optional_text(value: object, name: str) -> None:
    if value is not None and not isinstance(value, str):
        raise ValueError(f"{name} must be text.")


@dataclass(frozen=True)
class PaymentData:
    """A payment as reported by Backend C (or a development dataset).

    ``sent_at`` is India time without a timezone; an aware datetime is
    converted to India time.
    """

    payment_id: str
    invoice_id: str
    supplier_id: str
    amount: Decimal
    currency: str
    reference: Optional[str] = None
    beneficiary_account: Optional[str] = None
    sent_at: Optional[datetime] = None
    status: Optional[str] = None
    provider_id: Optional[str] = None
    total_debit_inr: Optional[Decimal] = None
    mid_market_rate: Optional[Decimal] = None
    fx_markup_cost_inr: Optional[Decimal] = None
    fees_incl_gst_inr: Optional[Decimal] = None
    total_cost_inr: Optional[Decimal] = None
    credited_date: Optional[date] = None
    #: Set by Backend C on payments priced from unconfirmed demo quotes.
    pricing_approval: Optional[str] = None

    def __post_init__(self) -> None:
        for name in ("payment_id", "invoice_id", "supplier_id"):
            _require_id(getattr(self, name), name)
        _require_amount(self.amount, "amount")
        _require_currency(self.currency)
        for name in ("reference", "beneficiary_account", "status", "provider_id",
                     "pricing_approval"):
            _optional_text(getattr(self, name), name)
        for name in ("total_debit_inr", "mid_market_rate"):
            if getattr(self, name) is not None:
                _require_amount(getattr(self, name), name)
        for name in ("fx_markup_cost_inr", "fees_incl_gst_inr", "total_cost_inr"):
            if getattr(self, name) is not None:
                _require_amount(getattr(self, name), name, allow_zero=True)
        if self.credited_date is not None and (
                not isinstance(self.credited_date, date) or isinstance(self.credited_date, datetime)):
            raise ValueError("credited_date must be a date.")
        if self.sent_at is not None:
            if not isinstance(self.sent_at, datetime):
                raise ValueError("sent_at must be a datetime.")
            if self.sent_at.tzinfo is not None:
                local = self.sent_at.astimezone(IST).replace(tzinfo=None)
                object.__setattr__(self, "sent_at", local)


@dataclass(frozen=True)
class SupplierData:
    """A supplier record as supplied. Its account has no agreed owner yet."""

    supplier_id: str
    name: Optional[str] = None
    country: Optional[str] = None
    currency: Optional[str] = None
    bank_account: Optional[str] = None

    def __post_init__(self) -> None:
        _require_id(self.supplier_id, "supplier_id")
        for name in ("name", "country", "currency", "bank_account"):
            _optional_text(getattr(self, name), name)


@dataclass(frozen=True)
class BankLine:
    """One bank-statement debit. ``line_id`` also holds a ``bank_line_id``."""

    line_id: str
    value_date: date
    debit_inr: Decimal
    reference: str = ""
    description: str = ""
    currency: str = "INR"

    def __post_init__(self) -> None:
        _require_id(self.line_id, "line_id")
        if not isinstance(self.value_date, date):
            raise ValueError("value_date must be a date.")
        _require_amount(self.debit_inr, "debit_inr")
        _require_currency(self.currency)
        _optional_text(self.reference, "reference")
        _optional_text(self.description, "description")
