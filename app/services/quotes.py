"""Ask Backend A for quotes. Pricing, conversion, ranking and the pricing policy
are all Backend A's: this layer keeps no approval list of its own.

Backend A is imported when a quote is requested, so the rest of the API
still runs where ``backend/route_quotes.py`` is not present yet.

Every quote returned is saved unchanged by ``quote_store`` so that
``POST /payments`` records exactly that quote instead of pricing again.
"""

import logging
import os
from dataclasses import asdict
from datetime import timedelta
from decimal import Decimal

from app.schemas.quotes import FxUsed, ProviderQuoteOut, QuoteBody, QuoteRequest, QuoteResponse
from app.services import quote_store

logger = logging.getLogger(__name__)

FX_ENV_VAR = "CBIQ_FX_RATES_FILE"
#: Optional FX age limit in whole hours. Unset: no limit, because neither the
#: Data team nor the project has set one. There is no default value.
FX_MAX_AGE_ENV_VAR = "CBIQ_FX_MAX_AGE_HOURS"


class QuoteError(Exception):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


def _pricing_unavailable(problem: Exception) -> QuoteError:
    logger.warning("Backend A pricing unavailable: %s", problem)  # may hold server paths
    return QuoteError(503, "PRICING_UNAVAILABLE", "Provider pricing is not available")


def fx_max_age() -> timedelta | None:
    """The configured FX age limit, or None (no freshness policy established)."""
    raw = os.getenv(FX_MAX_AGE_ENV_VAR)
    if raw is None or raw == "":
        return None
    if not raw.isdigit() or int(raw) <= 0:
        raise QuoteError(503, "CONFIGURATION_INVALID",
                         f"{FX_MAX_AGE_ENV_VAR} must be a whole number of hours above zero.")
    return timedelta(hours=int(raw))


def price(request: QuoteRequest) -> QuoteBody:
    """Price an invoice through Backend A's gate. Nothing is saved.

    Order: request checks, Backend A's pricing policy, then the FX snapshot,
    then Backend A's own quote (which applies the policy again). A currency
    whose pricing is not enabled never reaches the rates.
    """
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

    currency = request.currency
    if currency not in provider_configs.SUPPORTED_CURRENCIES:
        raise QuoteError(422, "UNSUPPORTED_CURRENCY", f"Unsupported currency '{currency}'.")
    if currency not in provider_configs.PRICING_ENABLED_CURRENCIES:
        raise QuoteError(503, "PRICING_NOT_APPROVED",
                         provider_configs.pricing_not_approved_message(currency))

    try:
        snapshot = fx_snapshot.load_fx_snapshot(
            os.getenv(FX_ENV_VAR) or None, max_age=fx_max_age())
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
        if result.unavailable_reason == route_quotes.PRICING_NOT_APPROVED:
            raise QuoteError(503, "PRICING_NOT_APPROVED", result.message or "Not approved")
        if result.unavailable_reason == route_quotes.UNSUPPORTED_CURRENCY:
            raise QuoteError(422, "UNSUPPORTED_CURRENCY", result.message or "Unsupported")
        raise QuoteError(503, "FX_RATE_UNAVAILABLE", result.message or "Quote unavailable")
    if result.pricing_approval != provider_configs.PROJECT_SUPPORTED_UNCONFIRMED:
        # Backend A returned prices under a status this layer does not know.
        raise _pricing_unavailable(ValueError(f"unexpected status {result.pricing_approval!r}"))

    assert result.cheapest_provider_id and result.most_expensive_provider_id
    stale_after = snapshot.stale_after
    return QuoteBody.model_validate({
        "invoice_id": result.invoice_id,
        "amount": amount,
        "currency": result.invoice_currency,
        "fx": FxUsed.model_validate({
            "usd_inr_rate": snapshot.rates["USD"],
            "invoice_inr_rate": snapshot.rates[result.invoice_currency],
            "as_of": snapshot.as_of.isoformat(), "retrieved_at": snapshot.retrieved_at,
            "freshness_policy": snapshot.freshness_policy,
            "stale_after": stale_after.isoformat() if stale_after else None,
            "source": snapshot.source, "rate_type": snapshot.rate_type}),
        "pricing_approval": result.pricing_approval,
        "gst_rate_on_fees": pricing.tax_rate,
        "quotes": [
            ProviderQuoteOut.model_validate(
                {**asdict(item.quote), "rank": rank, "provider_id": item.provider_id})
            for rank, item in enumerate(result.quotes, start=1)
        ],
        "cheapest_provider_id": result.cheapest_provider_id,
        "most_expensive_provider_id": result.most_expensive_provider_id,
    })


def quote(request: QuoteRequest) -> QuoteResponse:
    """Price the invoice, save the result unchanged, and return it with its quote ID."""
    priced = price(request)
    try:
        return quote_store.save(priced)
    except quote_store.QuoteStoreConfigError as problem:
        raise QuoteError(503, "CONFIGURATION_INVALID", str(problem)) from None
