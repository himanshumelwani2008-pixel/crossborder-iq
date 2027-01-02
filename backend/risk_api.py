"""HTTP API for Backend B (FastAPI).

Backend C can mount the routes in its own app::

    app.include_router(build_router(service))

Or run Backend B alone for development (no authentication; keep it on
127.0.0.1)::

    CBIQ_DATA_DIR=.../07_synthetic_demo_data uvicorn --factory backend.risk_api:create_app

Environment: CBIQ_DATA_DIR (required), CBIQ_DATA_PREFIX, CBIQ_BACKEND_C_URL,
CBIQ_SCORE_URL, CBIQ_SCORE_PASSWORD, CBIQ_RISK_DB_PATH (durable history; unset:
in memory).

Retries: send ``Idempotency-Key`` with ``POST /risk/assessments``. The same key
and the same body return the assessment already made (``Idempotent-Replayed:
true``); the same key with another body is 409. Without a key every request is
a new assessment: an intentional reassessment is simply a request without a key
or with a new one.
"""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import asdict
from pathlib import Path
from typing import Any, Literal, Optional

from fastapi import APIRouter, FastAPI, Header, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, Field

from backend.risk_anomaly import HttpAnomalyScorer
from backend.risk_history import (
    AssessmentRecord, AssessmentRepository, IdempotencyConflict, InMemoryAssessmentRepository,
)
from backend.risk_history_sqlite import ENV_VAR as DB_ENV_VAR, SqliteAssessmentRepository
from backend.risk_models import Recommendation, RiskLevel, Severity
from backend.risk_service import PaymentNotFound, RiskService
from backend.risk_sources import (
    HttpPaymentService, InvalidPaymentResponse, PaymentServiceUnavailable,
    load_dataset, load_purpose_codes, payment_from_mapping,
    HttpReconciliationSource,
)


class AssessmentRequest(BaseModel):
    """Give ``payment_id`` (Backend B looks it up) or ``payment`` (details)."""

    model_config = ConfigDict(extra="forbid")

    payment_id: Optional[str] = Field(default=None, min_length=1, max_length=80)
    payment: Optional[dict[str, Any]] = None
    documents: Optional[list[str]] = Field(default=None, max_length=50)
    stage: str = Field(default="monitoring", pattern="^(monitoring|pre_payment)$")


IDEMPOTENCY_KEY_PATTERN = r"^[A-Za-z0-9._:-]{1,100}$"
HISTORY_PAGE_MAX = 200


class ProblemDetail(BaseModel):
    """Backend B's error body for 401, 404, 409, 502, 503 and its own 422 checks."""

    detail: str


class FactorOut(BaseModel):
    code: str
    category: str
    severity: Severity
    weight: int
    points: int
    reason: str
    recommended_action: str
    evidence: list[str]


class AssessmentOut(BaseModel):
    assessment_id: str
    payment_id: str
    invoice_id: str
    supplier_id: str
    risk_score: int
    risk_level: RiskLevel
    recommendation: Recommendation
    risk_factors: list[FactorOut]
    risk_explanation: str
    assessment_status: Literal["COMPLETED", "INCOMPLETE"]
    checks_not_run: list[str]
    data_quality_warnings: list[str]
    assessed_at: str
    model_version: str
    settings_fingerprint: str
    input_fingerprint: str
    input_snapshot: str
    data_confidence: Literal["HIGH", "MEDIUM", "LOW"]
    insufficient_history: list[str]


class ExplanationOut(BaseModel):
    assessment_id: str
    risk_explanation: str
    risk_factors: list[FactorOut]
    checks_not_run: list[str]
    data_quality_warnings: list[str]
    data_confidence: Literal["HIGH", "MEDIUM", "LOW"]
    insufficient_history: list[str]


def _out(record: AssessmentRecord) -> AssessmentOut:
    data = asdict(record)
    data["assessed_at"] = record.assessed_at.isoformat()
    return AssessmentOut(**data)


def _fingerprint(body: AssessmentRequest) -> str:
    text = json.dumps(body.model_dump(), sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(text.encode()).hexdigest()


def _page(records: tuple[AssessmentRecord, ...], response: Response, limit: Optional[int],
          offset: int) -> list[AssessmentOut]:
    response.headers["X-Total-Count"] = str(len(records))
    chosen = records[offset:] if limit is None else records[offset:offset + limit]
    return [_out(r) for r in chosen]


def _reply(text: str) -> dict[str, Any]:
    return {"model": ProblemDetail, "description": text}


_NOT_FOUND: dict[int | str, dict[str, Any]] = {404: _reply("Assessment not found.")}
_CREATE_ERRORS: dict[int | str, dict[str, Any]] = {
    404: _reply("Payment not found."),
    409: _reply("Idempotency-Key was used for a different request, or that request is "
                "still being assessed."),
    # Field validation sends FastAPI's list body; the checks in ``create`` send text.
    422: {"description": "Invalid request",
          "content": {"application/json": {"schema": {"anyOf": [
              {"$ref": "#/components/schemas/HTTPValidationError"},
              {"$ref": "#/components/schemas/ProblemDetail"}]}}}},
    502: _reply("Backend C sent data that could not be read. No assessment was made."),
    503: _reply("Payment data is unavailable. No assessment was made."),
}


def build_router(service: RiskService) -> APIRouter:
    router = APIRouter(prefix="/risk", tags=["risk"])
    limit_query = Query(None, ge=1, le=HISTORY_PAGE_MAX,
                        description="Page size. Default: the whole history.")
    offset_query = Query(0, ge=0, description="Records to skip, oldest first.")

    def found(assessment_id: str) -> AssessmentRecord:
        record = service.repository.get(assessment_id)
        if record is None:
            raise HTTPException(404, "Assessment not found.")
        return record

    @router.post("/assessments", status_code=201, response_model=AssessmentOut,
                 responses=_CREATE_ERRORS)
    def create(body: AssessmentRequest, response: Response,
               idempotency_key: Optional[str] = Header(
                   None, alias="Idempotency-Key", pattern=IDEMPOTENCY_KEY_PATTERN,
                   description="Optional. Retrying with the same key and body returns the "
                               "same assessment instead of making another.")) -> AssessmentOut:
        if (body.payment_id is None) == (body.payment is None):
            raise HTTPException(422, "Send exactly one of payment_id or payment.")
        if idempotency_key is not None:
            try:
                earlier = service.repository.reserve(idempotency_key, _fingerprint(body))
            except IdempotencyConflict as error:
                raise HTTPException(409, str(error)) from None
            if earlier is not None:
                stored = service.repository.get(earlier)
                if stored is None:  # not reachable: the key is saved with its record
                    raise HTTPException(409, "Idempotency-Key names a missing assessment.")
                response.headers["Idempotent-Replayed"] = "true"
                return _out(stored)
        try:
            try:
                if body.payment is not None:
                    record = service.assess_payment(
                        payment_from_mapping(body.payment), body.documents, body.stage,
                        idempotency_key)
                else:
                    record = service.assess(body.payment_id or "", body.documents, body.stage,
                                            idempotency_key)
            except BaseException:
                if idempotency_key is not None:
                    service.repository.release(idempotency_key)
                raise
        except IdempotencyConflict as error:  # the key was taken over before the save
            raise HTTPException(409, str(error)) from None
        except PaymentNotFound as error:
            raise HTTPException(404, str(error)) from None
        except PaymentServiceUnavailable as error:
            raise HTTPException(503, f"{error} No assessment was made.") from None
        except InvalidPaymentResponse as error:
            raise HTTPException(502, f"{error} No assessment was made.") from None
        except ValueError as error:
            raise HTTPException(422, str(error)) from None
        return _out(record)

    @router.get("/assessments/{assessment_id}", response_model=AssessmentOut,
                responses=_NOT_FOUND)
    def read(assessment_id: str) -> AssessmentOut:
        return _out(found(assessment_id))

    @router.get("/assessments/{assessment_id}/explanation", response_model=ExplanationOut,
                responses=_NOT_FOUND)
    def explanation(assessment_id: str) -> ExplanationOut:
        out = _out(found(assessment_id))
        return ExplanationOut(**out.model_dump(include=set(ExplanationOut.model_fields)))

    # History: oldest first. ``X-Total-Count`` gives the full count for paging.
    @router.get("/payments/{payment_id}/assessments", response_model=list[AssessmentOut])
    def payment_history(payment_id: str, response: Response,
                        limit: Optional[int] = limit_query, offset: int = offset_query) -> list[AssessmentOut]:
        return _page(service.repository.by_payment(payment_id), response, limit, offset)

    @router.get("/invoices/{invoice_id}/assessments", response_model=list[AssessmentOut])
    def invoice_history(invoice_id: str, response: Response,
                        limit: Optional[int] = limit_query, offset: int = offset_query) -> list[AssessmentOut]:
        return _page(service.repository.by_invoice(invoice_id), response, limit, offset)

    @router.get("/suppliers/{supplier_id}/assessments", response_model=list[AssessmentOut])
    def supplier_history(supplier_id: str, response: Response,
                         limit: Optional[int] = limit_query, offset: int = offset_query) -> list[AssessmentOut]:
        return _page(service.repository.by_supplier(supplier_id), response, limit, offset)

    return router


def repository_from_env() -> AssessmentRepository:
    """SQLite history when CBIQ_RISK_DB_PATH is set, else in memory (lost on restart)."""
    path = os.getenv(DB_ENV_VAR)
    return SqliteAssessmentRepository(path) if path else InMemoryAssessmentRepository()


def create_app(service: Optional[RiskService] = None) -> FastAPI:
    if service is None:
        folder = os.getenv("CBIQ_DATA_DIR")
        if not folder:
            raise RuntimeError("Set CBIQ_DATA_DIR to a Data team dataset folder.")
        payments, reference = load_dataset(Path(folder), os.getenv("CBIQ_DATA_PREFIX", ""))
        url = os.getenv("CBIQ_BACKEND_C_URL")
        codes = {}
        invoices_file = Path(folder) / f"{os.getenv('CBIQ_DATA_PREFIX', '')}invoices.csv"
        if invoices_file.exists():
            codes = load_purpose_codes(invoices_file)
        service = RiskService(
            HttpPaymentService(url) if url else payments, reference,
            repository_from_env(), scorer=HttpAnomalyScorer.from_env(),
            purpose_codes=codes,
            reconciliation=HttpReconciliationSource(url) if url else None)
    app = FastAPI(title="CrossBorder IQ - Risk Assessment (Backend B)")
    app.include_router(build_router(service))
    return app
