"""The reconciliation endpoint."""

from collections import Counter

from fastapi import APIRouter

from app.schemas.reconciliation import ReconcileRequest, ReconcileResponse
from app.services.payment_records import current_records
from app.services.reconciliation import reconcile

router = APIRouter(tags=["reconciliation"])

_TYPES = ["matched", "needs_review", "unmatched_payment", "unmatched_bank_transaction"]


@router.post("/reconcile", response_model=ReconcileResponse)
def reconcile_statement(request: ReconcileRequest):
    """Compare bank lines with tracked payments. Nothing is saved."""
    transactions = [t.model_dump() for t in request.transactions]
    results = reconcile(current_records(), transactions)
    counts = Counter(r["result"] for r in results)
    return {
        "is_mock": True,
        "thresholds_are_provisional": True,
        "summary": {name: counts[name] for name in _TYPES},
        "results": results,
    }
