"""POST /quotes. The returned quote is saved unchanged for POST /payments; no payment is changed."""

from collections.abc import Callable, Coroutine
from typing import Any

from fastapi import APIRouter, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute

from app.schemas.quotes import ErrorResponse, QuoteRequest, QuoteResponse
from app.services import quotes as service


def _error(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(status_code=status,
                        content={"error": {"code": code, "message": message}})


class _QuoteRoute(APIRoute):
    """Give bad requests the same error shape, for this route only."""

    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        handler = super().get_route_handler()

        async def handle(request: Request) -> Response:
            try:
                return await handler(request)
            except RequestValidationError as problem:
                fields = sorted({str(e["loc"][-1]) for e in problem.errors()})
                return _error(422, "INVALID_REQUEST", "Invalid request: " + ", ".join(fields))

        return handle


router = APIRouter(tags=["quotes"], route_class=_QuoteRoute)


def _documented(description: str, *cases: tuple[str, str]) -> dict[str, Any]:
    examples = {code: {"value": {"error": {"code": code, "message": message}}}
                for code, message in cases}
    return {"model": ErrorResponse, "description": description,
            "content": {"application/json": {"examples": examples}}}


@router.post(
    "/quotes",
    response_model=QuoteResponse,
    responses={
        422: _documented(
            "The request or currency cannot be quoted",
            ("INVALID_REQUEST", "Invalid request: amount"),
            ("UNSUPPORTED_CURRENCY", "Unsupported currency 'XYZ'.")),
        503: _documented(
            "Pricing or a rate is not available. No quotes are returned",
            ("PRICING_NOT_APPROVED", "GBP provider pricing is not approved"),
            ("FX_RATE_UNAVAILABLE", "EUR/INR rate is missing"),
            ("FX_RATE_STALE", "Only when CBIQ_FX_MAX_AGE_HOURS is configured"),
            ("CONFIGURATION_INVALID", "CBIQ_FX_MAX_AGE_HOURS must be a whole number of hours"),
            ("FX_SNAPSHOT_INVALID", "The FX snapshot base currency must be INR."),
            ("PRICING_UNAVAILABLE", "Provider pricing is not available")),
    },
)
def create_quote(body: QuoteRequest) -> QuoteResponse | JSONResponse:
    """Rank every provider's synthetic quote for one invoice, cheapest first, and save it.

    Only currencies Backend A prices are quoted (USD, EUR, JPY today); none is
    Data-team approved, so ``confirmed`` is always false.
    """
    try:
        return service.quote(body)
    except service.QuoteError as problem:
        return _error(problem.status, problem.code, problem.message)
