"""GET /payments and GET /payments/{payment_id} (read-only)."""

from typing import Annotated

from fastapi import APIRouter, Query
from fastapi.responses import JSONResponse

from app.loaders.priority3 import DataError
from app.schemas.canonical import Payment, PaymentPage, PaymentQuery
from app.services import payment_catalog

router = APIRouter(prefix="/payments", tags=["payment records"])


def _error(http_status, code, message):
    return JSONResponse(status_code=http_status,
                        content={"error": {"code": code, "message": message}})


def _not_configured():
    return _error(503, "DATA_UNAVAILABLE", "Priority 3 data is not set up")


@router.get("", response_model=PaymentPage)
def list_payments(query: Annotated[PaymentQuery, Query()]):
    try:
        items, total, loaded = payment_catalog.search(query)
    except DataError as problem:
        return _error(503, "DATA_ERROR", str(problem))
    if query.source_generation == "priority3" and not loaded:
        return _not_configured()
    return {"total": total, "limit": query.limit, "offset": query.offset,
            "priority3_status": "loaded" if loaded else "not_configured",
            "items": items}


@router.get("/{payment_id}", response_model=Payment)
def read_payment(payment_id: str):
    try:
        payment, loaded = payment_catalog.find(payment_id)
    except DataError as problem:
        return _error(503, "DATA_ERROR", str(problem))
    if payment:
        return payment
    if not loaded and payment_id.startswith("P3"):
        return _not_configured()  # we cannot know whether it exists
    return _error(404, "NOT_FOUND", f"Payment {payment_id} does not exist")
