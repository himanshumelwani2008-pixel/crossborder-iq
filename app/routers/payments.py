"""The two payment tracking endpoints."""

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from app.schemas.payment import PaymentStatusResponse, StatusUpdate
from app.services import payment_store
from app.services.tracking import ReasonRequired, TransitionNotAllowed

router = APIRouter(prefix="/payments", tags=["payments"])


def _error(http_status, code, message):
    """Build an error reply in the shape proposed in the plan."""
    return JSONResponse(
        status_code=http_status,
        content={"error": {"code": code, "message": message}},
    )


@router.get("/{payment_id}/status", response_model=PaymentStatusResponse)
def read_status(payment_id: int):
    try:
        return payment_store.get_payment(payment_id)
    except payment_store.PaymentNotFound as problem:
        return _error(404, "NOT_FOUND", str(problem))


@router.post("/{payment_id}/status", response_model=PaymentStatusResponse)
def write_status(payment_id: int, update: StatusUpdate):
    try:
        return payment_store.update_status(payment_id, update.status, update.reason)
    except payment_store.PaymentNotFound as problem:
        return _error(404, "NOT_FOUND", str(problem))
    except TransitionNotAllowed as problem:
        return _error(409, "TRANSITION_NOT_ALLOWED", str(problem))
    except ReasonRequired as problem:
        return _error(422, "REASON_REQUIRED", str(problem))
