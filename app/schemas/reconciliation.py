"""Shapes of the data going in and out of POST /reconcile."""

from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class BankTransaction(BaseModel):
    """One debit line from a bank statement.

    ``value_date`` and ``debit_inr`` accept anything on purpose: a bad value
    must appear in the results as needs_review, not be dropped or guessed.
    """

    bank_line_id: str = Field(min_length=1, max_length=100)
    value_date: Any = None
    debit_inr: Any = None
    reference: str | None = Field(default=None, max_length=100)
    description: str | None = Field(default=None, max_length=500)
    currency: str | None = Field(
        default="INR", max_length=10,
        description="Anything but INR sends the line to review.")


class ReconcileRequest(BaseModel):
    transactions: list[BankTransaction] = Field(max_length=10000)


ResultType = Literal[
    "matched", "needs_review", "unmatched_payment", "unmatched_bank_transaction"
]


class Problem(BaseModel):
    code: Literal[
        "STATUS_NOT_ELIGIBLE", "AMOUNT_MISMATCH", "AMOUNT_INVALID", "AMOUNT_UNKNOWN",
        "DATE_OUT_OF_WINDOW", "DATE_INVALID", "DATE_UNKNOWN", "REFERENCE_DUPLICATE",
        "REFERENCE_NOT_ON_PAYMENT", "REFERENCE_MISSING", "CURRENCY_NOT_INR",
        "BANK_LINE_ID_DUPLICATE", "AMBIGUOUS_CANDIDATES",
        "POSSIBLE_REPEAT_UPLOAD", "LINE_ALREADY_USED"]
    message: str
    field: str


class ReconciliationResult(BaseModel):
    result: ResultType
    method: str
    explanation: str
    bank_line_id: str | None
    payment_id: int | str | None
    candidate_payment_ids: list[int | str]
    amount_difference_inr: Decimal | None
    days_after_initiation: int | None
    name_score: int | None
    problems: list[Problem]


class ReconcileResponse(BaseModel):
    is_mock: bool
    thresholds_are_provisional: bool
    summary: dict[ResultType, int]
    results: list[ReconciliationResult]


PaymentSource = Literal["mock", "priority3", "api"]


class RunRequest(ReconcileRequest):
    model_config = ConfigDict(extra="forbid")

    payment_source: PaymentSource


class Run(BaseModel):
    run_id: str
    created_at: datetime
    rules_version: str
    payment_source: PaymentSource
    statement_from: date | None
    statement_to: date | None
    is_mock: bool
    thresholds_are_provisional: bool
    summary: dict[ResultType, int]
    results: list[ReconciliationResult]


class PaymentReconciliation(BaseModel):
    """The standing position on one payment, from all saved runs."""

    run_id: str
    created_at: datetime
    rules_version: str
    statement_from: date | None
    statement_to: date | None
    confirmed: list[ReconciliationResult]
    unmatched: list[ReconciliationResult]
    candidates: list[ReconciliationResult]


class PaymentReconciliationResponse(BaseModel):
    payment_id: str
    reconciliation: PaymentReconciliation | None = Field(
        description="Standing position across all runs; null if no run included the payment.")
