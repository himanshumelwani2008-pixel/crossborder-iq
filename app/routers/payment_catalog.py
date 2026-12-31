"""Payment records: create, list and read.

``beneficiary_account`` is left out unless the request carries the header
X-Internal-Key matching CBIQ_INTERNAL_API_KEY (used by the risk service).
"""

import hmac
import os
from typing import Annotated, Any

from fastapi import APIRouter, Header, Query
from fastapi.responses import JSONResponse

from app.errors import documented, error
from app.loaders.priority3 import DataError
from app.schemas.canonical import Payment, PaymentPage, PaymentQuery
from app.schemas.payment import PaymentCreate
from app.services import payment_catalog, payment_repository, quotes

KEY_ENV_VAR = "CBIQ_INTERNAL_API_KEY"

router = APIRouter(prefix="/payments", tags=["payment records"])

InternalKey = Annotated[str | None, Header(alias="X-Internal-Key")]


def _authorised(key: str | None) -> bool:
    expected = os.getenv(KEY_ENV_VAR)
    if not expected or not key:
        return False
    return hmac.compare_digest(key.encode(), expected.encode())


def _with_account(payment: Any) -> dict[str, Any]:
    data = payment.model_dump(mode="json")
    data["beneficiary_account"] = payment_catalog.beneficiary_account(payment)
    return data


def _not_configured():
    return error(503, "DATA_UNAVAILABLE", "Priority 3 data is not set up")


@router.post("", response_model=Payment, status_code=201,
             responses=documented(404, 409, 422, 503))
def create_payment(body: PaymentCreate):
    """Record a payment from a saved quote (quote_id and quote_digest from POST /quotes).

    The saved quote's amounts are recorded as they were quoted; nothing is priced
    again. Refused: unknown, changed, expired or already used quotes, a request that
    does not match the quote, and currencies whose pricing is no longer enabled.
    No money moves.
    """
    try:
        return payment_repository.create(body)
    except quotes.QuoteError as problem:
        return error(problem.status, problem.code, problem.message)
    except payment_repository.Conflict as problem:
        return error(409, problem.code, problem.message)


@router.get("", response_model=PaymentPage, responses=documented(503))
def list_payments(query: Annotated[PaymentQuery, Query()], key: InternalKey = None):
    try:
        items, total, loaded = payment_catalog.search(query)
    except DataError as problem:
        return error(503, "DATA_ERROR", str(problem))
    if query.source_generation == "priority3" and not loaded:
        return _not_configured()
    page = {"total": total, "limit": query.limit, "offset": query.offset,
            "priority3_status": "loaded" if loaded else "not_configured",
            "items": items}
    if not _authorised(key):
        return page
    page["items"] = [
        {k: v for k, v in _with_account(item).items() if k != "history"} for item in items]
    return JSONResponse(page)


@router.get("/{payment_id}", response_model=Payment, responses=documented(404, 503))
def read_payment(payment_id: str, key: InternalKey = None):
    try:
        payment, loaded = payment_catalog.find(payment_id)
    except DataError as problem:
        return error(503, "DATA_ERROR", str(problem))
    if payment:
        return JSONResponse(_with_account(payment)) if _authorised(key) else payment
    if not loaded and payment_id.startswith("P3"):
        return _not_configured()  # we cannot know whether it exists
    return error(404, "NOT_FOUND", f"Payment {payment_id} does not exist")
