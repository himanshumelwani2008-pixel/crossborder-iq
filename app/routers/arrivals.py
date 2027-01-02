"""GET /arrival-estimates (Backend A): when a payment may arrive, per provider.

Read only. Nothing is saved, and no estimate is a delivery promise.
"""

from typing import Annotated, Any

from fastapi import APIRouter, Query
from fastapi.responses import JSONResponse

from app.errors import error
from app.routers.quotes import _QuoteRoute
from app.schemas.arrivals import INITIATED_AT_PATTERN, ArrivalErrorResponse, ArrivalEstimates
from app.services import arrivals as service

# Same 422 INVALID_REQUEST handling and error envelope as POST /quotes.
router = APIRouter(tags=["arrivals"], route_class=_QuoteRoute)


def _documented(description: str, *cases: tuple[str, str]) -> dict[str, Any]:
    examples = {code: {"value": {"error": {"code": code, "message": message}}}
                for code, message in cases}
    return {"model": ArrivalErrorResponse, "description": description,
            "content": {"application/json": {"examples": examples}}}


@router.get(
    "/arrival-estimates",
    response_model=ArrivalEstimates,
    responses={
        422: _documented(
            "The request cannot be estimated",
            ("INVALID_REQUEST", "Invalid request: initiated_at"),
            ("UNSUPPORTED_CURRENCY", "Unsupported currency 'XYZ'.")),
        503: _documented(
            "The provider configuration or settlement history cannot be read. No estimate",
            ("ARRIVAL_DATA_UNAVAILABLE", "Arrival history is not available")),
    },
)
def arrival_estimates(
    currency: Annotated[str, Query(pattern=r"^[A-Z]{3}$", examples=["USD"],
                                   description="Invoice currency; the corridor is INR-<currency>.")],
    initiated_at: Annotated[str | None, Query(
        pattern=INITIATED_AT_PATTERN, max_length=40, examples=["2026-01-07T10:00:00+05:30"],
        description="When the payment would be sent (ISO 8601 with offset). Default: now.")] = None,
) -> ArrivalEstimates | JSONResponse:
    """Compare recorded synthetic settlement times for every provider.

    Dates are P10 / P50 / P90 of past settlements for the same provider and
    corridor, counted in business days (Monday to Friday, no holidays
    configured) from the provider's processing date. A provider without
    history gets ``insufficient_data`` and no dates. Independent of pricing
    approval: a currency can have arrival history and still not be quoted.
    """
    try:
        return ArrivalEstimates.model_validate(service.estimate(currency, initiated_at))
    except service.ArrivalError as problem:
        return error(problem.status, problem.code, problem.message)
