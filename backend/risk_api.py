"""HTTP API for Backend B (FastAPI).

Backend C can mount the routes in its own app::

    app.include_router(build_router(service))

Or run Backend B alone for development (no authentication; keep it on
127.0.0.1)::

    CBIQ_DATA_DIR=.../07_synthetic_demo_data uvicorn --factory backend.risk_api:create_app

Environment: CBIQ_DATA_DIR (required), CBIQ_DATA_PREFIX, CBIQ_BACKEND_C_URL,
CBIQ_SCORE_URL, CBIQ_SCORE_PASSWORD.
"""

from __future__ import annotations

import os
from dataclasses import asdict
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, FastAPI, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from backend.risk_anomaly import HttpAnomalyScorer
from backend.risk_history import AssessmentRecord, InMemoryAssessmentRepository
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
    payment: Optional[dict] = None
    documents: Optional[list[str]] = Field(default=None, max_length=50)
    stage: str = Field(default="monitoring", pattern="^(monitoring|pre_payment)$")


class FactorOut(BaseModel):
    code: str
    category: str
    severity: str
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
    risk_level: str
    recommendation: str
    risk_factors: list[FactorOut]
    risk_explanation: str
    assessment_status: str
    checks_not_run: list[str]
    data_quality_warnings: list[str]
    assessed_at: str
    model_version: str
    settings_fingerprint: str
    input_fingerprint: str
    input_snapshot: str
    data_confidence: str
    insufficient_history: list[str]


class ExplanationOut(BaseModel):
    assessment_id: str
    risk_explanation: str
    risk_factors: list[FactorOut]
    checks_not_run: list[str]
    data_quality_warnings: list[str]
    data_confidence: str
    insufficient_history: list[str]


def _out(record: AssessmentRecord) -> AssessmentOut:
    data = asdict(record)
    data["assessed_at"] = record.assessed_at.isoformat()
    return AssessmentOut(**data)


def build_router(service: RiskService) -> APIRouter:
    router = APIRouter(prefix="/risk", tags=["risk"])

    def found(assessment_id: str) -> AssessmentRecord:
        record = service.repository.get(assessment_id)
        if record is None:
            raise HTTPException(404, "Assessment not found.")
        return record

    @router.post("/assessments", status_code=201, response_model=AssessmentOut)
    def create(body: AssessmentRequest):
        if (body.payment_id is None) == (body.payment is None):
            raise HTTPException(422, "Send exactly one of payment_id or payment.")
        try:
            if body.payment is not None:
                record = service.assess_payment(
                    payment_from_mapping(body.payment), body.documents, body.stage)
            else:
                record = service.assess(body.payment_id or "", body.documents, body.stage)
        except PaymentNotFound as error:
            raise HTTPException(404, str(error)) from None
        except PaymentServiceUnavailable as error:
            raise HTTPException(503, f"{error} No assessment was made.") from None
        except InvalidPaymentResponse as error:
            raise HTTPException(502, f"{error} No assessment was made.") from None
        except ValueError as error:
            raise HTTPException(422, str(error)) from None
        return _out(record)

    @router.get("/assessments/{assessment_id}", response_model=AssessmentOut)
    def read(assessment_id: str):
        return _out(found(assessment_id))

    @router.get("/assessments/{assessment_id}/explanation", response_model=ExplanationOut)
    def explanation(assessment_id: str):
        out = _out(found(assessment_id))
        return ExplanationOut(**out.model_dump(include=set(ExplanationOut.model_fields)))

    @router.get("/payments/{payment_id}/assessments", response_model=list[AssessmentOut])
    def payment_history(payment_id: str):
        return [_out(r) for r in service.repository.by_payment(payment_id)]

    @router.get("/invoices/{invoice_id}/assessments", response_model=list[AssessmentOut])
    def invoice_history(invoice_id: str):
        return [_out(r) for r in service.repository.by_invoice(invoice_id)]

    @router.get("/suppliers/{supplier_id}/assessments", response_model=list[AssessmentOut])
    def supplier_history(supplier_id: str):
        return [_out(r) for r in service.repository.by_supplier(supplier_id)]

    return router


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
            InMemoryAssessmentRepository(), scorer=HttpAnomalyScorer.from_env(),
            purpose_codes=codes,
            reconciliation=HttpReconciliationSource(url) if url else None)
    app = FastAPI(title="CrossBorder IQ - Risk Assessment (Backend B)")
    app.include_router(build_router(service))
    return app
