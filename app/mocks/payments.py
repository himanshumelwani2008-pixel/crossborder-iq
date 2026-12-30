"""TEMPORARY MOCK DATA. Invented payments for development and testing only.

Replace when the Data teammate's payment records and the database are ready.
"""

from datetime import datetime, timedelta, timezone

from app.services.tracking import PaymentStatus, new_event

# The usual route of a successful payment, used to build sample histories.
_PATH = [
    PaymentStatus.CREATED,
    PaymentStatus.INITIATED,
    PaymentStatus.PROCESSING,
    PaymentStatus.COMPLETED,
]


def _mock_payment(payment_id, status):
    start = datetime(2026, 12, 1, 9, 0, tzinfo=timezone.utc)
    history = [
        new_event(step, changed_at=start + timedelta(minutes=5 * number))
        for number, step in enumerate(_PATH[: _PATH.index(status) + 1])
    ]
    return {
        "payment_id": payment_id,
        "status": status,
        "is_mock": True,
        "history": history,
    }


def build_mock_payments():
    """Return a fresh set of the three TEMPORARY payments, keyed by ID."""
    return {
        1: _mock_payment(1, PaymentStatus.CREATED),
        2: _mock_payment(2, PaymentStatus.PROCESSING),
        3: _mock_payment(3, PaymentStatus.COMPLETED),
    }
