"""Shapes of the data going in and out of POST /reconcile."""

from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, Field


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


class ReconcileRequest(BaseModel):
    transactions: list[BankTransaction] = Field(max_length=10000)


ResultType = Literal[
    "matched", "needs_review", "unmatched_payment", "unmatched_bank_transaction"
]


class ReconciliationResult(BaseModel):
    result: ResultType
    method: str
    explanation: str
    bank_line_id: str | None
    payment_id: int | None
    candidate_payment_ids: list[int]
    amount_difference_inr: Decimal | None
    days_after_initiation: int | None
    name_score: int | None


class ReconcileResponse(BaseModel):
    is_mock: bool
    thresholds_are_provisional: bool
    summary: dict[ResultType, int]
    results: list[ReconciliationResult]
