"""Backend A: optional mounting of Backend B's risk routes in the main application.

Off by default. The main application then behaves exactly as before, and Backend B
runs as its own service (``uvicorn --factory backend.risk_api:create_app``).

With ``CBIQ_RISK_ROUTES=mounted``, Backend B's own router (``build_router``) is
included unchanged. Its routes, schemas and error bodies are Backend B's. Two
adapters give it Backend C's data in-process. They hand Backend B exactly what
Backend C's HTTP API would serve, and Backend B's own parsers (``payment_from_mapping``
and ``from_view``) read it:

* ``CatalogPaymentService``: ``GET /payments/{id}`` and the paged ``GET /payments``,
  read with the internal key, so beneficiary accounts are included, as over HTTP;
* ``CatalogReconciliationSource``: ``GET /payments/{id}/reconciliation``.

No scoring, matching, pricing or transaction identity lives here. Problem codes
are passed through unchanged, including codes this module does not know.

Access: every mounted ``/risk`` route requires ``X-Internal-Key`` equal to
``CBIQ_INTERNAL_API_KEY``, the project's existing service key. Mounting is
refused when the key is not configured. This is a prototype gate for synthetic
data, **not production authentication**. It has no users, roles or key rotation.
"""

from __future__ import annotations

import hmac
import json
import os
from pathlib import Path
from typing import Any, Optional

from fastapi import APIRouter, FastAPI, HTTPException, Request, Security
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import Response
from fastapi.routing import APIRoute
from fastapi.security import APIKeyHeader
from pydantic import BaseModel

from app.loaders.priority3 import DataError
from app.routers.payment_catalog import KEY_ENV_VAR
from app.schemas.canonical import PaymentQuery
from app.services import payment_catalog
from backend.risk_bank import Reconciliation, from_view
from backend.risk_records import PaymentData
from backend.risk_sources import (
    InvalidPaymentResponse, PaymentServiceUnavailable, payment_from_mapping)

#: ``mounted`` includes Backend B's routes. Unset or empty: not mounted (the default).
MOUNT_ENV_VAR = "CBIQ_RISK_ROUTES"
MOUNTED = "mounted"
#: Every route Backend B's router mounts lives under this prefix.
RISK_PREFIX = "/risk"
_PAGE = 200  # the largest page GET /payments serves (PaymentQuery.limit)
_IDENTITY = ("invoice_id", "supplier_id", "amount", "currency")


class RiskMountError(RuntimeError):
    """The risk routes were requested but cannot be mounted safely."""


def mount_requested() -> bool:
    """True for ``CBIQ_RISK_ROUTES=mounted``; False when unset or empty. Anything else is refused."""
    raw = os.getenv(MOUNT_ENV_VAR)
    if raw is None or raw == "":
        return False
    if raw == MOUNTED:
        return True
    raise RiskMountError(
        f"{MOUNT_ENV_VAR} must be '{MOUNTED}' or unset; got an unsupported value.")


def _as_json(payment: Any) -> dict[str, Any]:
    """What GET /payments/{id} serves to a caller with the internal key."""
    data: dict[str, Any] = payment.model_dump(mode="json")
    data["beneficiary_account"] = payment_catalog.beneficiary_account(payment)
    return data


def _lacks_identity(row: dict[str, Any]) -> bool:
    return any(row.get(name) is None for name in _IDENTITY)


def _parse(row: dict[str, Any]) -> PaymentData:
    try:
        return payment_from_mapping(row)
    except (ValueError, TypeError, AttributeError) as problem:
        raise InvalidPaymentResponse(f"Invalid payment from Backend C: {problem}") from None


class CatalogPaymentService:
    """Backend B's ``PaymentService``, read from Backend C's payment catalogue in-process.

    Behaves like ``backend.risk_sources.HttpPaymentService`` against Backend C's API:
    an unknown payment is None; Priority 3 data that is not loaded, or cannot be
    read, is ``PaymentServiceUnavailable`` (C answers 503 there); records without
    invoice, supplier, amount or currency are refused for assessment and left out
    of history (reported in ``skipped``).
    """

    def __init__(self) -> None:
        self.skipped: tuple[str, ...] = ()

    def get_payment(self, payment_id: str) -> Optional[PaymentData]:
        try:
            payment, loaded = payment_catalog.find(payment_id)
        except DataError:
            raise PaymentServiceUnavailable("Backend C payment data cannot be read.") from None
        if payment is None:
            if not loaded and payment_id.startswith("P3"):
                raise PaymentServiceUnavailable("Priority 3 data is not set up.")
            return None
        row = _as_json(payment)
        if _lacks_identity(row):
            raise ValueError(f"Payment {payment_id} has no invoice, supplier, amount or "
                             "currency, so it cannot be assessed.")
        return _parse(row)

    def list_payments(self) -> tuple[PaymentData, ...]:
        rows: list[dict[str, Any]] = []
        try:
            while True:
                items, total, _ = payment_catalog.search(
                    PaymentQuery(limit=_PAGE, offset=len(rows)))
                rows.extend({k: v for k, v in _as_json(item).items() if k != "history"}
                            for item in items)
                if len(rows) >= total or not items:
                    break
        except DataError:
            raise PaymentServiceUnavailable("Backend C payment data cannot be read.") from None
        usable = [row for row in rows if not _lacks_identity(row)]
        missing = len(rows) - len(usable)
        self.skipped = (
            (f"{missing} payment(s) without invoice, supplier, amount or currency "
             "were left out of history.",) if missing else ())
        return tuple(_parse(row) for row in usable)


def _codes_are_text(view: dict[str, Any]) -> bool:
    """Every problem code is non-empty text. Unknown codes are fine and are kept."""
    for group in ("confirmed", "unmatched", "candidates"):
        for item in view.get(group) or ():
            for problem in item.get("problems") or ():
                code = problem.get("code") if isinstance(problem, dict) else None
                if not isinstance(code, str) or not code:
                    return False
    return True


class CatalogReconciliationSource:
    """Backend B's ``ReconciliationSource``: Backend C's saved view for one payment.

    It calls Backend C's own handler for ``GET /payments/{id}/reconciliation``, so it
    follows whatever that endpoint does (which runs, which dates) without copying
    Backend C's rules. An unknown payment, or one never reconciled, is None: "not
    reconciled", never "confirmed". C's 503 is ``PaymentServiceUnavailable``. A view
    Backend B cannot trust is ``InvalidPaymentResponse``; nothing is repaired or guessed.
    Problem codes are kept as they are, including codes this module does not know.
    """

    def get(self, payment_id: str) -> Optional[Reconciliation]:
        from app.routers.reconciliation import read_payment_reconciliation

        answer = read_payment_reconciliation(payment_id)
        if isinstance(answer, Response):  # C's error reply: {"error": {"code", "message"}}
            if answer.status_code == 404:
                return None
            raise PaymentServiceUnavailable(
                f"Backend C returned HTTP {answer.status_code} for the reconciliation.")
        try:
            # A JSON round trip, as over HTTP: Backend B reads JSON values only.
            body = json.loads(json.dumps(answer, default=str))
            if body["payment_id"] != payment_id:
                raise ValueError("different payment_id")
            view = body["reconciliation"]
            if view is None:
                return None
            if not isinstance(view, dict) or not _codes_are_text(view):
                raise ValueError("problem codes must be text")
            return from_view(view, payment_id)
        except (KeyError, TypeError, ValueError):
            raise InvalidPaymentResponse("Invalid reconciliation from Backend C.") from None


#: Declared as an OpenAPI security scheme ("InternalKey"). Not user authentication.
_KEY_HEADER = APIKeyHeader(
    name="X-Internal-Key", scheme_name="InternalKey", auto_error=False,
    description="Server-only prototype service key (CBIQ_INTERNAL_API_KEY). Not user "
                "authentication; never send it from a browser.")


def _require_key(given: Optional[str] = Security(_KEY_HEADER)) -> None:
    """Refuse a request without the configured internal key. Same reply for missing and wrong."""
    expected = os.getenv(KEY_ENV_VAR)
    if not expected or not given or not hmac.compare_digest(given.encode(), expected.encode()):
        raise HTTPException(401, "A valid X-Internal-Key header is required.")


class RiskError(BaseModel):
    """Backend B's error body: ``{"detail": "..."}``."""

    detail: str


def _reply(text: str) -> dict[str, Any]:
    return {"model": RiskError, "description": text}


_UNAUTHORISED: dict[int | str, dict[str, Any]] = {401: _reply("Missing or wrong X-Internal-Key.")}
_NOT_FOUND: dict[int | str, dict[str, Any]] = {404: _reply("Assessment not found.")}
#: The errors each Backend B route raises (backend/risk_api.py build_router), for OpenAPI.
#: Documentation only: nothing here changes a reply.
RISK_ERRORS: dict[tuple[str, str], dict[int | str, dict[str, Any]]] = {
    ("POST", "/risk/assessments"): {
        404: _reply("Payment not found."),
        502: _reply("Backend C sent a payment that could not be read. No assessment was made."),
        503: _reply("Payment data is unavailable. No assessment was made.")},
    ("GET", "/risk/assessments/{assessment_id}"): _NOT_FOUND,
    ("GET", "/risk/assessments/{assessment_id}/explanation"): _NOT_FOUND,
    ("GET", "/risk/payments/{payment_id}/assessments"): {},
    ("GET", "/risk/invoices/{invoice_id}/assessments"): {},
    ("GET", "/risk/suppliers/{supplier_id}/assessments"): {},
}


def build_risk_service() -> Any:
    """Backend B's ``RiskService``, wired the way ``backend.risk_api.create_app`` wires it,
    with Backend C's data read in-process instead of over HTTP."""
    from backend.risk_anomaly import HttpAnomalyScorer
    from backend.risk_history import InMemoryAssessmentRepository
    from backend.risk_service import RiskService
    from backend.risk_sources import load_dataset, load_purpose_codes

    folder = os.getenv("CBIQ_DATA_DIR")
    if not folder:
        raise RiskMountError("Set CBIQ_DATA_DIR to a Data team dataset folder (Backend B's "
                             "supplier and invoice reference data) before mounting the risk routes.")
    prefix = os.getenv("CBIQ_DATA_PREFIX", "")
    try:
        _, reference = load_dataset(Path(folder), prefix)
    except (OSError, ValueError) as problem:
        raise RiskMountError(f"Backend B reference data cannot be loaded: {problem}") from None
    invoices_file = Path(folder) / f"{prefix}invoices.csv"
    codes = load_purpose_codes(invoices_file) if invoices_file.exists() else {}
    return RiskService(
        CatalogPaymentService(), reference, InMemoryAssessmentRepository(),
        scorer=HttpAnomalyScorer.from_env(), purpose_codes=codes,
        reconciliation=CatalogReconciliationSource())


def mount_risk_routes(app: FastAPI, service: Any = None) -> None:
    """Include Backend B's router under the internal-key gate. Refuses to mount without a key."""
    from backend.risk_api import build_router

    if not os.getenv(KEY_ENV_VAR):
        raise RiskMountError(
            f"{MOUNT_ENV_VAR}={MOUNTED} needs {KEY_ENV_VAR}: the risk routes have no other "
            "access control, so they are not mounted without it.")
    router = build_router(service if service is not None else build_risk_service())
    for route in router.routes:  # this fresh router instance only; documentation, not behaviour
        if isinstance(route, APIRoute):
            for method in route.methods or ():
                route.responses = {**route.responses, **RISK_ERRORS.get((method, route.path), {})}
    gated = APIRouter(dependencies=[Security(_require_key)], responses=_UNAUTHORISED)
    gated.include_router(router)
    app.include_router(gated)


def is_risk_path(path: str) -> bool:
    return path == RISK_PREFIX or path.startswith(RISK_PREFIX + "/")


async def risk_validation_error(request: Request, problem: RequestValidationError) -> Response:
    """Backend B's own 422 body, as its standalone service sends it."""
    return await request_validation_exception_handler(request, problem)
