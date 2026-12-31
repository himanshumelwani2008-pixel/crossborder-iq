"""Request and response shapes for POST /quotes.

Field names of a quote are Backend A's ``CostQuote`` names. No prices,
rates or formulas live here.
"""

from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class QuoteRequest(BaseModel):
    """The invoice to price. The caller never supplies exchange rates."""

    model_config = ConfigDict(extra="forbid", strict=True)

    invoice_id: str = Field(min_length=1, max_length=100, pattern=r"\S", examples=["INV-EXAMPLE"])
    amount: str = Field(
        pattern=r"^\d{1,13}(\.\d{1,8})?$", examples=["1000.00"],
        description="Invoice amount as a decimal string, above zero.")
    currency: str = Field(pattern=r"^[A-Z]{3}$", examples=["USD"])


class FxUsed(BaseModel):
    """The rates behind a quote, in INR per 1 unit."""

    usd_inr_rate: Decimal
    invoice_inr_rate: Decimal
    as_of: str
    source: str | None
    rate_type: str | None
    file_status: str | None = Field(
        description="Label inside the rate file. 'live' does not mean fetched just now.")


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


class QuoteResponse(BaseModel):
    invoice_id: str
    amount: Decimal
    currency: str
    fx: FxUsed
    gst_rate_on_fees: Decimal
    quotes: list[ProviderQuoteOut]
    cheapest_provider_id: str
    most_expensive_provider_id: str
    data_is_synthetic: Literal[True] = True


class ErrorDetail(BaseModel):
    code: Literal["INVALID_REQUEST", "UNSUPPORTED_CURRENCY",
                  "FX_RATE_UNAVAILABLE", "PRICING_UNAVAILABLE"]
    message: str


class ErrorResponse(BaseModel):
    error: ErrorDetail
