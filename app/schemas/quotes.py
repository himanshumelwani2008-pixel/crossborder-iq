"""Request and response shapes for POST /quotes.

Field names of a quote are Backend A's ``CostQuote`` names. No prices,
rates, formulas or pricing policy live here.
"""

from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class QuoteRequest(BaseModel):
    """The invoice to price. The caller never supplies exchange rates."""

    model_config = ConfigDict(extra="forbid", strict=True)

    invoice_id: str = Field(min_length=1, max_length=100, pattern=r"\S", examples=["INV-EXAMPLE"])
    # [0-9], not \d: \d also matches other scripts' digits (for example "１０００"),
    # which Decimal would silently read as 1000.
    amount: str = Field(
        pattern=r"^[0-9]{1,13}(\.[0-9]{1,8})?$", examples=["1000.00"],
        description="Invoice amount as a decimal string of ASCII digits, above zero.")
    currency: str = Field(pattern=r"^[A-Z]{3}$", examples=["USD"])


class FxUsed(BaseModel):
    """The rates behind a quote, in INR per 1 unit."""

    usd_inr_rate: Decimal
    invoice_inr_rate: Decimal
    as_of: str = Field(description="Date the source observed the rates. Show it to the user.")
    retrieved_at: str | None = Field(description="When the Data team fetched them.")
    freshness_policy: Literal["not_established", "configured"] = Field(
        description="not_established: no maximum FX age has been set by the Data team or "
                    "the project, so the rates' age was NOT checked.")
    stale_after: str | None = Field(
        description="When a configured age limit expires; null without a freshness policy.")
    source: str
    rate_type: str


class ProviderQuoteOut(BaseModel):
    rank: int = Field(description="1 is the cheapest by total additional cost.")
    provider_id: str
    provider_name: str
    fx_markup_cost_inr: Decimal
    fixed_fee_inr: Decimal
    percentage_fee_inr: Decimal
    intermediary_fee_inr: Decimal
    tax_amount_inr: Decimal
    total_fee_cost_inr: Decimal
    total_additional_cost_inr: Decimal
    total_rupee_outlay: Decimal = Field(description="Synthetic estimate, not a bank debit.")
    true_cost_percentage: Decimal


class QuoteBody(BaseModel):
    """A priced quote before it is saved. Never returned on its own."""

    invoice_id: str
    amount: Decimal
    currency: str
    fx: FxUsed
    gst_rate_on_fees: Decimal
    quotes: list[ProviderQuoteOut]
    cheapest_provider_id: str
    most_expensive_provider_id: str
    data_is_synthetic: Literal[True] = True
    pricing_approval: Literal["project_supported_unconfirmed"] = Field(
        description="Backend A's status. Pricing is produced by project decision; "
                    "no currency has explicit Data-team approval.")
    confirmed: Literal[False] = Field(
        default=False, description="Always false: no quote is Data-team approved.")


class QuoteResponse(QuoteBody):
    """The quote as saved. POST /payments refers to it by quote_id and quote_digest."""

    quote_id: str = Field(description="Identifies this saved, unchangeable quote.")
    created_at: str
    expires_at: str = Field(
        description="After this, POST /payments refuses the quote. Prototype validity "
                    "window, not a price guarantee.")
    quote_digest: str = Field(
        description="SHA-256 of the saved quote. Detects a changed record; it is not a "
                    "signature and guarantees nothing about payment.")


class ErrorDetail(BaseModel):
    code: Literal["INVALID_REQUEST", "UNSUPPORTED_CURRENCY", "PRICING_NOT_APPROVED",
                  "FX_RATE_UNAVAILABLE", "FX_RATE_STALE", "FX_SNAPSHOT_INVALID",
                  "PRICING_UNAVAILABLE", "CONFIGURATION_INVALID"]
    message: str


class ErrorResponse(BaseModel):
    error: ErrorDetail
