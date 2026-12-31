"""Shapes of the data going in and out of the payment endpoints."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.services.tracking import PaymentStatus


class StatusUpdate(BaseModel):
    """What the caller sends to change a status."""

    status: PaymentStatus
    reason: str | None = None


class StatusEvent(BaseModel):
    """One line of a payment's history."""

    status: PaymentStatus
    changed_at: datetime | None  # None when the source gives only a date
    reason: str | None


class PaymentStatusResponse(BaseModel):
    """What both payment endpoints send back."""

    payment_id: int | str  # int only for the three legacy mock payments
    status: PaymentStatus
    is_mock: bool
    history: list[StatusEvent]


class PaymentCreate(BaseModel):
    """A payment to record from a saved quote. Costs come from that quote, never the caller.

    ``quote_id`` and ``quote_digest`` are copied from the POST /quotes response;
    invoice_id, amount, currency and provider_id must agree with that quote.
    """

    model_config = ConfigDict(extra="forbid", strict=True)

    quote_id: str = Field(pattern=r"^QTE-[0-9A-F]{32}$")
    quote_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    invoice_id: str = Field(min_length=1, max_length=100, pattern=r"\S")
    supplier_id: str = Field(min_length=1, max_length=100, pattern=r"\S")
    supplier_name: str = Field(min_length=1, max_length=200, pattern=r"\S")
    amount: str = Field(pattern=r"^\d{1,13}(\.\d{1,8})?$")
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    provider_id: str = Field(min_length=1, max_length=50)
    reference: str | None = Field(default=None, min_length=1, max_length=35, pattern=r"\S")
    beneficiary_account: str | None = Field(default=None, min_length=1, max_length=64)
