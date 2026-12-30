"""Payment status rules. No web code here.

TEMPORARY: the status names and transitions still need team confirmation.
Change them in this file only.
"""

from datetime import datetime, timezone
from enum import Enum


class PaymentStatus(str, Enum):
    """Every status a payment can have."""

    CREATED = "CREATED"
    INITIATED = "INITIATED"
    PROCESSING = "PROCESSING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    RETURNED = "RETURNED"


S = PaymentStatus  # short name to keep the table readable

# From each status: the statuses it may move to next.
ALLOWED_TRANSITIONS = {
    S.CREATED: {S.INITIATED, S.FAILED},
    S.INITIATED: {S.PROCESSING, S.FAILED},
    S.PROCESSING: {S.COMPLETED, S.FAILED, S.RETURNED},
    S.COMPLETED: {S.RETURNED},
    S.FAILED: set(),
    S.RETURNED: set(),
}

# Moving to one of these needs an explanation.
REASON_REQUIRED = {S.FAILED, S.RETURNED}


class TransitionNotAllowed(Exception):
    """The requested status change breaks the table above."""


class ReasonRequired(Exception):
    """A failed or returned payment was given no reason."""


def new_event(status, reason=None, changed_at=None):
    """Make one history entry. The time is in UTC."""
    return {
        "status": status,
        "changed_at": changed_at or datetime.now(timezone.utc),
        "reason": reason,
    }


def change_status(payment, new_status, reason=None):
    """Check the rules, then update the payment and add to its history.

    If a rule is broken, the payment is left exactly as it was.
    """
    current = payment["status"]
    if new_status not in ALLOWED_TRANSITIONS[current]:
        raise TransitionNotAllowed(
            f"Cannot move from {current.value} to {new_status.value}"
        )

    reason = (reason or "").strip() or None  # blank text counts as no reason
    if new_status in REASON_REQUIRED and reason is None:
        raise ReasonRequired(f"{new_status.value} needs a reason")

    payment["status"] = new_status
    payment["history"].append(new_event(new_status, reason))
