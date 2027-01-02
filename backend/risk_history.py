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


class IdempotencyConflict(Exception):
    """An Idempotency-Key names a different request, or one still in progress."""


class AssessmentRepository(Protocol):
    def add(self, record: AssessmentRecord, idempotency_key: Optional[str] = None) -> None: ...
    def get(self, assessment_id: str) -> Optional[AssessmentRecord]: ...
    def by_payment(self, payment_id: str) -> tuple[AssessmentRecord, ...]: ...
    def by_invoice(self, invoice_id: str) -> tuple[AssessmentRecord, ...]: ...
    def by_supplier(self, supplier_id: str) -> tuple[AssessmentRecord, ...]: ...
    def reserve(self, key: str, fingerprint: str) -> Optional[str]: ...
    def release(self, key: str) -> None: ...


class InMemoryAssessmentRepository:
    """Append-only, oldest first. Everything is lost when the process stops."""

    def __init__(self) -> None:
        self._records: dict[str, AssessmentRecord] = {}
        # key -> (request fingerprint, assessment_id or None while in progress)
        self._keys: dict[str, tuple[str, Optional[str]]] = {}
        self._lock = threading.Lock()

    def add(self, record: AssessmentRecord, idempotency_key: Optional[str] = None) -> None:
        with self._lock:
            if record.assessment_id in self._records:
                raise ValueError("assessment_id already exists; history is never overwritten.")
            if idempotency_key is not None:
                fingerprint, saved = self._keys.get(idempotency_key, ("", "released"))
                if saved is not None:  # saved by another request, or released
                    raise IdempotencyConflict(
                        "Idempotency-Key is no longer reserved for this request; nothing was saved.")
                self._keys[idempotency_key] = (fingerprint, record.assessment_id)
            self._records[record.assessment_id] = record

    def reserve(self, key: str, fingerprint: str) -> Optional[str]:
        """See ``SqliteAssessmentRepository.reserve``."""
        with self._lock:
            if key not in self._keys:
                self._keys[key] = (fingerprint, None)
                return None
            known, assessment_id = self._keys[key]
            if known != fingerprint:
                raise IdempotencyConflict("Idempotency-Key was already used for a different request.")
            if assessment_id is None:
                raise IdempotencyConflict(
                    "A request with this Idempotency-Key is still being assessed. Retry shortly.")
            return assessment_id

    def release(self, key: str) -> None:
        with self._lock:
            if key in self._keys and self._keys[key][1] is None:
                del self._keys[key]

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
