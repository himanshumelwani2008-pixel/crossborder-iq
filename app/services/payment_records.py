"""Join tracked payments with the details reconciliation needs."""

from datetime import timedelta, timezone

from app.mocks.payment_details import PAYMENT_DETAILS
from app.services import payment_store
from app.services.reconciliation import PaymentRecord

IST = timezone(timedelta(hours=5, minutes=30))  # bank dates are Indian dates


def current_records():
    """Build records from the live tracking status and history."""
    records = []
    for payment_id, details in PAYMENT_DETAILS.items():
        payment = payment_store.get_payment(payment_id)
        initiated = next(
            (e["changed_at"] for e in payment["history"]
             if e["status"].value == "INITIATED"), None)
        records.append(PaymentRecord(
            payment_id=payment_id,
            status=payment["status"].value,
            initiated_on=initiated.astimezone(IST).date() if initiated else None,
            **details,
        ))
    return records
