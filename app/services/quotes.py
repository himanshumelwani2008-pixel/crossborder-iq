"""Ask Backend A for quotes. Pricing, conversion and ranking are all Backend A's.

Backend A is imported when a quote is requested, so the rest of the API
still runs where ``backend/route_quotes.py`` is not present yet.
"""

import logging
from dataclasses import asdict
from decimal import Decimal

from app.loaders import fx_rates
from app.schemas.quotes import FxUsed, ProviderQuoteOut, QuoteRequest, QuoteResponse

logger = logging.getLogger(__name__)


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
        from backend import cost_models, provider_configs, route_quotes
        pricing = provider_configs.load_canonical_pricing()  # once per request
    except (ImportError, ValueError) as problem:
        raise _pricing_unavailable(problem) from None

    try:
        snapshot = fx_rates.load_snapshot()
    except fx_rates.RatesUnreadable as problem:
        raise QuoteError(503, "FX_RATE_UNAVAILABLE", str(problem)) from None

    invoice = cost_models.Invoice(request.invoice_id, amount, request.currency)
    try:
        # The same pricing object gives both the fees and the provider IDs.
        result = route_quotes.quote_invoice_routes(
            invoice, snapshot.rates, pricing=pricing)  # type: ignore[arg-type]
    except ValueError as problem:
        raise QuoteError(422, "INVALID_REQUEST", str(problem)) from None

    if result.status != route_quotes.AVAILABLE:
        message = result.message or "Quote unavailable"
        if result.unavailable_reason == route_quotes.UNSUPPORTED_CURRENCY:
            raise QuoteError(422, "UNSUPPORTED_CURRENCY", message)
        if not snapshot.configured:
            message = "No FX rate source is configured"
        raise QuoteError(503, "FX_RATE_UNAVAILABLE", message)

    assert snapshot.as_of is not None  # available implies a dated USD rate
    assert result.cheapest_provider_id and result.most_expensive_provider_id
    return QuoteResponse(
        invoice_id=result.invoice_id,
        amount=amount,
        currency=result.invoice_currency,
        fx=FxUsed.model_validate({
            "usd_inr_rate": snapshot.rates["USD"],
            "invoice_inr_rate": snapshot.rates[result.invoice_currency],
            "as_of": snapshot.as_of, "source": snapshot.source,
            "rate_type": snapshot.rate_type, "file_status": snapshot.file_status}),
        gst_rate_on_fees=pricing.tax_rate,
        quotes=[
            ProviderQuoteOut.model_validate(
                {**asdict(item.quote), "rank": rank, "provider_id": item.provider_id})
            for rank, item in enumerate(result.quotes, start=1)
        ],
        cheapest_provider_id=result.cheapest_provider_id,
        most_expensive_provider_id=result.most_expensive_provider_id,
    )
