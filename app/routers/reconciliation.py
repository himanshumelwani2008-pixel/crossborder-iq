"""Reconciliation endpoints. Backend C's rules are the only authoritative matcher."""

from collections import Counter
from typing import Annotated

from fastapi import APIRouter, Header, Response

from app.errors import documented, error
from app.loaders.priority3 import DataError
from app.schemas.reconciliation import (
    PaymentReconciliationResponse, ReconcileRequest, ReconcileResponse, Run, RunRequest)
from app.services import payment_catalog, reconciliation_runs
from app.services.payment_records import current_records
from app.services.reconciliation import reconcile
from app.services.reconciliation_runs import RESULT_TYPES

router = APIRouter(tags=["reconciliation"])


@router.post("/reconcile", response_model=ReconcileResponse)
def reconcile_statement(request: ReconcileRequest):
    """Preview against the three mock payments. Nothing is saved."""
    transactions = [t.model_dump() for t in request.transactions]
    results = reconcile(current_records(), transactions)
    counts = Counter(r["result"] for r in results)
    return {
        "is_mock": True,
        "thresholds_are_provisional": True,
        "summary": {name: counts[name] for name in RESULT_TYPES},
        "results": results,
    }


IDEMPOTENCY_KEY_PATTERN = r"^[A-Za-z0-9._:-]{1,100}$"


@router.post("/reconciliation-runs", response_model=Run, status_code=201,
             responses=documented(409, 503))
def create_run(request: RunRequest, response: Response,
               idempotency_key: Annotated[str | None, Header(
                   alias="Idempotency-Key", pattern=IDEMPOTENCY_KEY_PATTERN,
                   description="Optional. A retry with the same key and body returns the run "
                               "already saved (Idempotent-Replayed: true). The same key with "
                               "another body is 409 IDEMPOTENCY_KEY_REUSED.")] = None):
    """Reconcile a statement against one payment source and save the result."""
    try:
        run, replayed = reconciliation_runs.create_once(
            request.payment_source, [t.model_dump() for t in request.transactions],
            idempotency_key)
    except reconciliation_runs.IdempotencyKeyReused as problem:
        return error(409, "IDEMPOTENCY_KEY_REUSED", str(problem))
    except reconciliation_runs.SourceUnavailable as problem:
        return error(503, "DATA_UNAVAILABLE", str(problem))
    except DataError as problem:
        return error(503, "DATA_ERROR", str(problem))
    if replayed:
        response.headers["Idempotent-Replayed"] = "true"
    return run


@router.get("/reconciliation-runs/{run_id}", response_model=Run, responses=documented(404))
def read_run(run_id: str):
    run = reconciliation_runs.get(run_id)
    return run or error(404, "NOT_FOUND", f"Run {run_id} does not exist")


@router.get("/payments/{payment_id}/reconciliation",
            response_model=PaymentReconciliationResponse, responses=documented(404, 503))
def read_payment_reconciliation(payment_id: str):
    try:
        payment, _ = payment_catalog.find(payment_id)
    except DataError as problem:
        return error(503, "DATA_ERROR", str(problem))
    if payment is None:
        return error(404, "NOT_FOUND", f"Payment {payment_id} does not exist")
    return {"payment_id": payment_id,
            "reconciliation": reconciliation_runs.latest_for(
                payment_id,
                payment.sent_at.date().isoformat() if payment.sent_at else None)}
