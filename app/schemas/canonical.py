"""The canonical payment model served by GET /payments.

A missing value is None (JSON null), never zero. Money is Decimal and is
sent as a JSON string.

``total_debit_inr`` is a SYNTHETIC ESTIMATE. It is not the amount that
left the bank; bank debits are not part of this model. ``expected_debit_inr``
is its older name, kept so existing callers still work.
"""

import datetime as dt
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, computed_field

from app.services.tracking import PaymentStatus

SourceGeneration = Literal["priority3", "mock", "api"]
ExpectedDebitSource = Literal[
    "priority3_synthetic_estimate", "mock_value", "quote_synthetic_estimate"]


class HistoryEntry(BaseModel):
    status: PaymentStatus
    changed_at: dt.datetime | None  # None when the source gives only a date
    changed_on: dt.date
    reason: str | None = None


class PaymentSummary(BaseModel):
    """One payment, without its history. IDs are always strings."""

    model_config = ConfigDict(frozen=True)

    payment_id: str
    source_generation: SourceGeneration
    invoice_id: str | None
    supplier_id: str | None
    supplier_name: str | None
    provider_id: str | None
    provider_name: str | None
    reference: str | None
    amount: Decimal | None
    currency: str | None
    mid_market_rate: Decimal | None
    fx_markup_cost_inr: Decimal | None
    fees_incl_gst_inr: Decimal | None
    total_cost_inr: Decimal | None
    total_debit_inr: Decimal | None
    expected_debit_source: ExpectedDebitSource | None
    status: PaymentStatus
    sent_at: dt.datetime | None
    processing_start_date: dt.date | None
    credited_date: dt.date | None  # beneficiary credit, NOT a bank value_date
    is_mock: bool
    pricing_approval: str | None = None  # known only for payments created here
    quote_id: str | None = None  # the saved quote a payment created here was recorded from

    @computed_field  # type: ignore[prop-decorator]
    @property
    def expected_debit_inr(self) -> Decimal | None:
        """Deprecated alias of total_debit_inr."""
        return self.total_debit_inr


class Payment(PaymentSummary):
    history: list[HistoryEntry]


class PaymentQuery(BaseModel):
    """Filters and paging. An unknown parameter is an error, not ignored."""

    model_config = ConfigDict(extra="forbid")

    status: PaymentStatus | None = None
    supplier_id: str | None = None
    invoice_id: str | None = None
    source_generation: SourceGeneration | None = None
    limit: int = Field(default=50, ge=1, le=200)
    offset: int = Field(default=0, ge=0)


class PaymentPage(BaseModel):
    total: int
    limit: int
    offset: int
    priority3_status: Literal["loaded", "not_configured"]
    items: list[PaymentSummary]
