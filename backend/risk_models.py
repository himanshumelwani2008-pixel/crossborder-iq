"""Data models for the CrossBorder IQ risk engine (Backend B, Module 1).

These classes only hold data and check field types, in the same style as
``backend.cost_models``. Business rules live in ``backend.risk_rules``.

All suppliers, invoices and account numbers used with these models in
CrossBorder IQ are synthetic hackathon data.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Optional


def _require_text(value: object, field_name: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field_name} must be non-empty text.")


@dataclass(frozen=True)
class InvoiceRecord:
    """One supplier invoice, either the new one or a past one.

    Attributes:
        invoice_id: Our platform's unique ID for this record.
        supplier_id: Our platform's ID for the supplier.
        invoice_number: The number printed on the supplier's invoice.
        amount: Invoice amount in ``currency`` (Decimal, never float).
        currency: Three-letter uppercase code such as ``"USD"``.
        invoice_date: Date printed on the invoice.
    """

    invoice_id: str
    supplier_id: str
    invoice_number: str
    amount: Decimal
    currency: str
    invoice_date: date

    def __post_init__(self) -> None:
        _require_text(self.invoice_id, "invoice_id")
        _require_text(self.supplier_id, "supplier_id")
        _require_text(self.invoice_number, "invoice_number")
        if not isinstance(self.amount, Decimal) or not self.amount.is_finite():
            raise ValueError("amount must be a finite Decimal.")
        if self.amount <= 0:
            raise ValueError("amount must be greater than zero.")
        code = self.currency
        if not (
            isinstance(code, str)
            and len(code) == 3
            and code.isascii()
            and code.isalpha()
            and code.isupper()
        ):
            raise ValueError("currency must be a three-letter uppercase code.")
        # datetime is a subclass of date, so it is rejected explicitly.
        if not isinstance(self.invoice_date, date) or isinstance(
            self.invoice_date, datetime
        ):
            raise ValueError("invoice_date must be a datetime.date.")


@dataclass(frozen=True)
class RiskSettings:
    """Adjustable rule settings.

    The defaults are hackathon assumptions for the team to confirm. They are
    not banking or regulatory standards.

    Attributes:
        required_documents: Documents every payment must have.
        min_history_for_amount_check: Fewest past invoices needed before
            judging whether an amount is unusual.
        large_amount_multiplier: Flag an amount above this many times the
            supplier's median past amount.
    """

    required_documents: frozenset[str] = frozenset(
        {"invoice", "purchase_order", "shipping_document"}
    )
    min_history_for_amount_check: int = 5
    large_amount_multiplier: Decimal = Decimal("3")

    def __post_init__(self) -> None:
        if not isinstance(self.required_documents, frozenset):
            raise ValueError("required_documents must be a frozenset.")
        for name in self.required_documents:
            _require_text(name, "required_documents entry")
        minimum = self.min_history_for_amount_check
        if isinstance(minimum, bool) or not isinstance(minimum, int) or minimum < 1:
            raise ValueError("min_history_for_amount_check must be an int of 1 or more.")
        multiplier = self.large_amount_multiplier
        if (
            not isinstance(multiplier, Decimal)
            or not multiplier.is_finite()
            or multiplier <= 1
        ):
            raise ValueError("large_amount_multiplier must be a Decimal above 1.")


class CheckName(StrEnum):
    MISSING_DOCUMENTS = "missing_documents"
    DUPLICATE_INVOICE = "duplicate_invoice"
    BENEFICIARY_CHANGE = "beneficiary_change"
    UNUSUAL_AMOUNT = "unusual_amount"


class CheckStatus(StrEnum):
    FLAGGED = "flagged"
    """The rule found something a person should review."""

    CLEAR = "clear"
    """The rule ran and found nothing."""

    NOT_CHECKED = "not_checked"
    """There was not enough information. This does NOT mean safe."""


@dataclass(frozen=True)
class CheckResult:
    """The outcome of one rule.

    Attributes:
        check: Which rule this is.
        status: Flagged, clear or not checked.
        explanation: Plain-language reason.
        recommendation: What to do next, or ``None`` when clear.
        related_ids: IDs of past invoices that triggered the flag.
    """

    check: CheckName
    status: CheckStatus
    explanation: str
    recommendation: Optional[str] = None
    related_ids: tuple[str, ...] = field(default=())


# ---------------------------------------------------------------------------
# Module 2: scoring and classification
# ---------------------------------------------------------------------------


class RiskLevel(StrEnum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"


class Recommendation(StrEnum):
    """Advice for a person. None of these approves, rejects or sends money."""

    CONTINUE_STANDARD_CHECKS = "CONTINUE_STANDARD_CHECKS"
    REVIEW_REQUIRED = "REVIEW_REQUIRED"
    MANUAL_REVIEW_BEFORE_PAYMENT = "MANUAL_REVIEW_BEFORE_PAYMENT"


class Severity(StrEnum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
    UNKNOWN = "UNKNOWN"
    """The check could not run, so its severity is not known."""


@dataclass(frozen=True)
class ScoringSettings:
    """Rule weights and level thresholds.

    The defaults are hackathon assumptions, not validated on real fraud data.

    Score ranges: LOW is below ``medium_threshold``; MEDIUM runs from
    ``medium_threshold`` to below ``high_threshold``; HIGH runs to below
    ``critical_threshold``; CRITICAL is ``critical_threshold`` and above.

    Attributes:
        beneficiary_change_weight: Points for a changed bank account.
        duplicate_invoice_weight: Points for a possible duplicate.
        unusual_amount_weight: Points for an unusually large amount.
        missing_documents_weight: Points for missing documents (once,
            however many are missing).
        medium_threshold: Lowest MEDIUM score.
        high_threshold: Lowest HIGH score.
        critical_threshold: Lowest CRITICAL score.
        not_checked_minimum_score: The score is at least this if any check
            could not run.
    """

    beneficiary_change_weight: int = 60
    duplicate_invoice_weight: int = 60
    unusual_amount_weight: int = 30
    missing_documents_weight: int = 30
    medium_threshold: int = 30
    high_threshold: int = 60
    critical_threshold: int = 80
    not_checked_minimum_score: int = 30

    def __post_init__(self) -> None:
        for name, value in vars(self).items():
            if isinstance(value, bool) or not isinstance(value, int):
                raise ValueError(f"{name} must be a whole number (int).")
            if not 1 <= value <= 100:
                raise ValueError(f"{name} must be from 1 to 100.")
        if self.medium_threshold >= self.high_threshold:
            raise ValueError("medium_threshold must be below high_threshold.")
        if self.high_threshold >= self.critical_threshold:
            raise ValueError("high_threshold must be below critical_threshold.")
        for check in CheckName:
            if self.weight_for(check) < self.medium_threshold:
                raise ValueError(
                    f"{check.value}_weight must be at least medium_threshold, "
                    "so that a flagged check is never rated LOW."
                )
        if not (
            self.medium_threshold
            <= self.not_checked_minimum_score
            < self.high_threshold
        ):
            raise ValueError(
                "not_checked_minimum_score must be in the MEDIUM range."
            )

    def weight_for(self, check: CheckName) -> int:
        return getattr(self, f"{check.value}_weight")


@dataclass(frozen=True)
class RiskIssue:
    """One check that was flagged or could not run.

    ``points`` is the rule's weight if flagged, and 0 if not checked.
    """

    check: CheckName
    status: CheckStatus
    severity: Severity
    points: int
    explanation: str
    recommended_action: str


@dataclass(frozen=True)
class RiskAssessment:
    """The overall result for one payment.

    ``risk_score`` is a rule-based priority for review from 0 to 100. It is
    not a probability of fraud.
    """

    risk_score: int
    risk_level: RiskLevel
    recommendation: Recommendation
    detected_issues: tuple[RiskIssue, ...]
    explanation: str
    check_results: tuple[CheckResult, ...]
