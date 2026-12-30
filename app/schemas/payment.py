"""Shapes of the data going in and out of the payment endpoints."""

from datetime import datetime

from pydantic import BaseModel

from app.services.tracking import PaymentStatus


class StatusUpdate(BaseModel):
    """What the caller sends to change a status."""

    status: PaymentStatus
    reason: str | None = None


class StatusEvent(BaseModel):
    """One line of a payment's history."""

    status: PaymentStatus
    changed_at: datetime
    reason: str | None


class PaymentStatusResponse(BaseModel):
    """What both payment endpoints send back."""

    payment_id: int
    status: PaymentStatus
    is_mock: bool
    history: list[StatusEvent]
