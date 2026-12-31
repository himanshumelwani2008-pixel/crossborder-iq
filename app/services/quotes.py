"""Ask Backend A for quotes. Pricing, conversion and ranking are all Backend A's.

Backend A is imported when a quote is requested, so the rest of the API
still runs where ``backend/route_quotes.py`` is not present yet.
"""

import logging
import os
from dataclasses import asdict
from decimal import Decimal

from app.schemas.quotes import FxUsed, ProviderQuoteOut, QuoteRequest, QuoteResponse

logger = logging.getLogger(__name__)

DEMO_ENV_VAR = "CBIQ_DEMO_MODE"
FX_ENV_VAR = "CBIQ_FX_RATES_FILE"


def demo_mode() -> bool:
    """Off unless CBIQ_DEMO_MODE=1. It only allows UNCONFIRMED synthetic pricing."""
    return os.getenv(DEMO_ENV_VAR) == "1"


class QuoteError(Exception):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


def _pricing_unavailable(problem: Exception) -> QuoteError:
    logger.warning("Backend A pricing unavailable: %s", problem)  # may hold server paths
    return QuoteError(503, "PRICING_UNAVAILABLE", "Provider pricing is not available")


def quote(request: QuoteRequest) -> QuoteResponse:
    amount = Decimal(request.amount)
    if amount <= 0:
        raise QuoteError(422, "INVALID_REQUEST", "amount must be above zero")
    if request.currency == "INR":
        raise QuoteError(422, "INVALID_REQUEST", "currency must be a foreign currency, not INR")

    try:
        from backend import cost_models, fx_snapshot, provider_configs, route_quotes
        pricing = provider_configs.load_canonical_pricing()  # once per request
    except (ImportError, ValueError) as problem:
        raise _pricing_unavailable(problem) from None

    # Approval comes first: no rate can make unapproved pricing quotable.
    currency = request.currency
    if currency not in provider_configs.SUPPORTED_CURRENCIES:
        raise QuoteError(422, "UNSUPPORTED_CURRENCY", f"Unsupported currency '{currency}'.")
    approval = provider_configs.pricing_approval(currency)
    if approval == provider_configs.NOT_APPROVED:
        raise QuoteError(503, "PRICING_NOT_APPROVED",
                         provider_configs.pricing_not_approved_message(currency))
    if approval == provider_configs.UNCONFIRMED and not demo_mode():
        raise QuoteError(503, "CONFIRMATION_PENDING",
                         f"{currency} provider pricing has no Data-team approval yet.")

    try:
        snapshot = fx_snapshot.load_fx_snapshot(os.getenv(FX_ENV_VAR) or None)
    except fx_snapshot.FxRateStale as problem:
        raise QuoteError(503, "FX_RATE_STALE", str(problem)) from None
    except fx_snapshot.FxSnapshotInvalid as problem:
        raise QuoteError(503, "FX_SNAPSHOT_INVALID", str(problem)) from None

    invoice = cost_models.Invoice(request.invoice_id, amount, currency)
    try:
        # The same pricing object gives both the fees and the provider IDs.
        result = route_quotes.quote_invoice_routes(
            invoice, snapshot.rates, pricing=pricing)  # type: ignore[arg-type]
    except ValueError as problem:
        raise QuoteError(422, "INVALID_REQUEST", str(problem)) from None

    if result.status != route_quotes.AVAILABLE:
        raise QuoteError(503, "FX_RATE_UNAVAILABLE", result.message or "Quote unavailable")

    assert result.cheapest_provider_id and result.most_expensive_provider_id
    return QuoteResponse(
        invoice_id=result.invoice_id,
        amount=amount,
        currency=result.invoice_currency,
        fx=FxUsed.model_validate({
            "usd_inr_rate": snapshot.rates["USD"],
            "invoice_inr_rate": snapshot.rates[result.invoice_currency],
            "as_of": snapshot.as_of.isoformat(), "retrieved_at": snapshot.retrieved_at,
            "stale_after": snapshot.stale_after.isoformat(), "source": snapshot.source,
            "rate_type": snapshot.rate_type}),
        pricing_approval=approval,  # type: ignore[arg-type]  # not_approved refused above
        confirmed=approval == provider_configs.APPROVED_SYNTHETIC,
        gst_rate_on_fees=pricing.tax_rate,
        quotes=[
            ProviderQuoteOut.model_validate(
                {**asdict(item.quote), "rank": rank, "provider_id": item.provider_id})
            for rank, item in enumerate(result.quotes, start=1)
        ],
        cheapest_provider_id=result.cheapest_provider_id,
        most_expensive_provider_id=result.most_expensive_provider_id,
    )
