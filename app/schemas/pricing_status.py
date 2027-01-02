"""Response model for GET /pricing-status (Backend A)."""

from typing import Literal

from pydantic import BaseModel, Field

Approval = Literal["project_supported_unconfirmed", "pending_data_confirmation",
                   "pending_written_approval"]


class CurrencyStatus(BaseModel):
    currency: str = Field(examples=["USD"])
    pricing_approval: Approval = Field(
        description="Backend A's policy. No value means Data-team approval.")
    pricing_enabled: bool = Field(description="Backend A prices this currency.")
    rate_in_snapshot: bool | None = Field(
        description="The FX snapshot has an INR rate for it; null when the snapshot cannot be read.")
    quotable: bool = Field(
        description="Backend A's own pricing gate accepted a test invoice just now (nothing saved).")
    unavailable_code: str | None = Field(
        description="The error POST /quotes would return, such as PRICING_NOT_APPROVED or "
                    "FX_RATE_UNAVAILABLE; null when quotable.")


class ProviderInfo(BaseModel):
    provider_id: str = Field(examples=["PROV_A"])
    provider_name: str = Field(examples=["Provider A"])


class PricingStatus(BaseModel):
    currencies: list[CurrencyStatus]
    providers: list[ProviderInfo] = Field(description="From providers.json, in file order.")
    fx_as_of: str | None = Field(description="Observation date of the FX snapshot, or null.")
    fx_problem: str | None = Field(
        description="FX_SNAPSHOT_INVALID or FX_RATE_STALE when the snapshot cannot be used.")
    confirmed: Literal[False] = Field(description="No pricing is Data-team approved.")
