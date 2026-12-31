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
    """A payment to record. Costs come from the server's own quote, never the caller."""

    model_config = ConfigDict(extra="forbid", strict=True)

    invoice_id: str = Field(min_length=1, max_length=100, pattern=r"\S")
    supplier_id: str = Field(min_length=1, max_length=100, pattern=r"\S")
    supplier_name: str = Field(min_length=1, max_length=200, pattern=r"\S")
    amount: str = Field(pattern=r"^\d{1,13}(\.\d{1,8})?$")
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    provider_id: str = Field(min_length=1, max_length=50)
    reference: str | None = Field(default=None, min_length=1, max_length=35, pattern=r"\S")
    beneficiary_account: str | None = Field(default=None, min_length=1, max_length=64)
