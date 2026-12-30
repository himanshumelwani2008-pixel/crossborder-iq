"""TEMPORARY storage: payments are kept in memory and lost on restart.

The database will replace this file later.
"""

from copy import deepcopy
from threading import Lock

from app.mocks.payments import build_mock_payments
from app.services.tracking import change_status

_payments = build_mock_payments()
_lock = Lock()  # lets only one request read or change payments at a time


class PaymentNotFound(Exception):
    """No payment has this ID."""


def _find(payment_id):
    if payment_id not in _payments:
        raise PaymentNotFound(f"Payment {payment_id} does not exist")
    return _payments[payment_id]


def get_payment(payment_id):
    """Return a copy, so callers cannot change stored data by accident."""
    with _lock:
        return deepcopy(_find(payment_id))


def update_status(payment_id, new_status, reason=None):
    """Change a payment's status and return a copy of the result."""
    with _lock:
        payment = _find(payment_id)
        change_status(payment, new_status, reason)
        return deepcopy(payment)


def reset():
    """Restore the original mock payments (used by the tests)."""
    with _lock:
        _payments.clear()
        _payments.update(build_mock_payments())
