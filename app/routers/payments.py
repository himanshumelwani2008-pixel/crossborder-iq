"""The two payment tracking endpoints, for every kind of payment ID."""

from fastapi import APIRouter

from app.errors import documented, error
from app.loaders.priority3 import DataError
from app.mocks.payment_details import PAYMENT_DETAILS
from app.schemas.payment import PaymentStatusResponse, StatusUpdate
from app.services import payment_catalog, payment_repository, payment_store
from app.services.tracking import ReasonRequired, TransitionNotAllowed

router = APIRouter(prefix="/payments", tags=["payments"])


def _mock_number(payment_id: str) -> int | None:
    return next((n for n in PAYMENT_DETAILS if payment_id == str(n)), None)


def _view(payment):
    return {"payment_id": payment.payment_id, "status": payment.status,
            "is_mock": payment.is_mock,
            "history": [entry.model_dump() for entry in payment.history]}


def _missing(payment_id):
    return error(404, "NOT_FOUND", f"Payment {payment_id} does not exist")


@router.get("/{payment_id}/status", response_model=PaymentStatusResponse,
            responses=documented(404, 503))
def read_status(payment_id: str):
    number = _mock_number(payment_id)
    if number is not None:
        return payment_store.get_payment(number)
    try:
        payment, _ = payment_catalog.find(payment_id)
    except DataError as problem:
        return error(503, "DATA_ERROR", str(problem))
    return _view(payment) if payment else _missing(payment_id)


@router.post("/{payment_id}/status", response_model=PaymentStatusResponse,
             responses=documented(404, 409, 422, 503))
def write_status(payment_id: str, update: StatusUpdate):
    number = _mock_number(payment_id)
    try:
        if number is not None:
            return payment_store.update_status(number, update.status, update.reason)
        payment, _ = payment_catalog.find(payment_id)
        if payment is None:
            return _missing(payment_id)
        if payment.source_generation == "priority3":
            return error(409, "READ_ONLY_PAYMENT", "Priority 3 records cannot be changed")
        updated = payment_repository.update_status(payment_id, update.status, update.reason)
        return _view(updated) if updated else _missing(payment_id)
    except DataError as problem:
        return error(503, "DATA_ERROR", str(problem))
    except TransitionNotAllowed as problem:
        return error(409, "TRANSITION_NOT_ALLOWED", str(problem))
    except ReasonRequired as problem:
        return error(422, "REASON_REQUIRED", str(problem))
