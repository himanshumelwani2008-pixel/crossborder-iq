"""GET /pricing-status (Backend A): which currencies can be quoted now, read only.

It reports Backend A's existing policy (``backend/provider_configs.py``) and
whether the FX snapshot has each rate. Nothing is priced or saved, so the
frontend can show availability without creating quotes.
"""

import os

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from app.errors import documented, error
from app.schemas.pricing_status import PricingStatus
from app.schemas.quotes import QuoteRequest
from app.services import quotes as quote_service

router = APIRouter(tags=["quotes"])


@router.get("/pricing-status", response_model=PricingStatus, responses=documented(503))
def pricing_status() -> PricingStatus | JSONResponse:
    """Per-currency pricing policy and rate availability, and the canonical providers."""
    from backend import fx_snapshot, provider_configs

    try:
        pricing = provider_configs.load_canonical_pricing()
    except ValueError:
        return error(503, "PRICING_UNAVAILABLE", "Provider pricing is not available")
    rates: dict[str, object] | None = None
    as_of = problem = None
    try:
        snapshot = fx_snapshot.load_fx_snapshot(
            os.getenv(quote_service.FX_ENV_VAR) or None, max_age=quote_service.fx_max_age())
        rates, as_of = dict(snapshot.rates), snapshot.as_of.isoformat()
    except fx_snapshot.FxRateStale:
        problem = "FX_RATE_STALE"
    except fx_snapshot.FxSnapshotInvalid:
        problem = "FX_SNAPSHOT_INVALID"
    except quote_service.QuoteError as failure:  # a bad FX age setting
        problem = failure.code
    currencies = []
    for code in provider_configs.SUPPORTED_CURRENCIES:
        enabled = code in provider_configs.PRICING_ENABLED_CURRENCIES
        has_rate = None if rates is None else code in rates
        try:  # the same gate POST /quotes uses; price() never saves anything
            quote_service.price(QuoteRequest(invoice_id="PRICING-STATUS", amount="1",
                                             currency=code))
            unavailable = None
        except quote_service.QuoteError as failure:
            unavailable = failure.code
        currencies.append({
            "currency": code, "pricing_approval": provider_configs.pricing_approval(code),
            "pricing_enabled": enabled, "rate_in_snapshot": has_rate,
            "quotable": unavailable is None, "unavailable_code": unavailable})
    return PricingStatus.model_validate({
        "currencies": currencies,
        "providers": [{"provider_id": p.provider_id, "provider_name": p.provider_name}
                      for p in pricing.providers],
        "fx_as_of": as_of, "fx_problem": problem, "confirmed": False})
