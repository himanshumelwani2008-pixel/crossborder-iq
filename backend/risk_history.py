"""Risk assessment history: the only records Backend B owns.

The engine does not know about storage. A database adapter only needs to
implement ``AssessmentRepository``.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from datetime import datetime
from typing import Optional, Protocol

from backend.risk_engine import RiskFactor
from backend.risk_models import Recommendation, RiskLevel


@dataclass(frozen=True)
class AssessmentRecord:
    """One immutable assessment. A re-assessment creates a new record."""

    assessment_id: str
    payment_id: str
    invoice_id: str
    supplier_id: str
    risk_score: int
    risk_level: RiskLevel
    recommendation: Recommendation
    risk_factors: tuple[RiskFactor, ...]
    risk_explanation: str
    assessment_status: str  # "COMPLETED", or "INCOMPLETE" if a check did not run
    checks_not_run: tuple[str, ...]
    data_quality_warnings: tuple[str, ...]
    assessed_at: datetime  # UTC
    model_version: str
    settings_fingerprint: str
    input_fingerprint: str
    input_snapshot: str  # JSON; bank accounts masked
    data_confidence: str = "LOW"
    insufficient_history: tuple[str, ...] = ()


class AssessmentRepository(Protocol):
    def add(self, record: AssessmentRecord) -> None: ...
    def get(self, assessment_id: str) -> Optional[AssessmentRecord]: ...
    def by_payment(self, payment_id: str) -> tuple[AssessmentRecord, ...]: ...
    def by_invoice(self, invoice_id: str) -> tuple[AssessmentRecord, ...]: ...
    def by_supplier(self, supplier_id: str) -> tuple[AssessmentRecord, ...]: ...


class InMemoryAssessmentRepository:
    """Append-only, oldest first. Everything is lost when the process stops."""

    def __init__(self) -> None:
        self._records: dict[str, AssessmentRecord] = {}
        self._lock = threading.Lock()

    def add(self, record: AssessmentRecord) -> None:
        with self._lock:
            if record.assessment_id in self._records:
                raise ValueError("assessment_id already exists; history is never overwritten.")
            self._records[record.assessment_id] = record

    def get(self, assessment_id: str) -> Optional[AssessmentRecord]:
        with self._lock:
            return self._records.get(assessment_id)

    def _where(self, name: str, value: str) -> tuple[AssessmentRecord, ...]:
        with self._lock:
            return tuple(r for r in self._records.values() if getattr(r, name) == value)

    def by_payment(self, payment_id: str) -> tuple[AssessmentRecord, ...]:
        return self._where("payment_id", payment_id)

    def by_invoice(self, invoice_id: str) -> tuple[AssessmentRecord, ...]:
        return self._where("invoice_id", invoice_id)

    def by_supplier(self, supplier_id: str) -> tuple[AssessmentRecord, ...]:
        return self._where("supplier_id", supplier_id)
