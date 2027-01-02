"""Response model for GET /arrival-estimates (Backend A)."""

from typing import Literal

from pydantic import BaseModel, Field

INITIATED_AT_PATTERN = (r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}"
                        r"(:[0-9]{2}(\.[0-9]{1,6})?)?(Z|[+-][0-9]{2}:[0-9]{2})$")


class Percentiles(BaseModel):
    lower: int = Field(description="Percentile used for earliest_arrival (10).")
    expected: int = Field(description="Percentile used for expected_arrival (50).")
    upper: int = Field(description="Percentile used for latest_arrival (90).")
    method: str = Field(description="Always nearest-rank.")


class ProviderArrival(BaseModel):
    provider_id: str = Field(examples=["PROV_A"])
    provider_name: str = Field(examples=["Provider A"])
    status: Literal["estimated", "insufficient_data", "error"] = Field(
        description="insufficient_data and error carry no dates.")
    processing_date: str | None = Field(
        description="Date (YYYY-MM-DD) the provider starts processing, after its India-time cut-off.")
    earliest_arrival: str | None = Field(description="P10 of recorded settlement times. Not a guarantee.")
    expected_arrival: str | None = Field(description="P50 of recorded settlement times. Not a guarantee.")
    latest_arrival: str | None = Field(description="P90 of recorded settlement times. Not a guarantee.")
    sample_count: int = Field(description="Recorded settlements used for this provider and corridor.")
    data_quality: Literal["high", "medium", "low", "none"] | None
    percentiles: Percentiles | None
    warnings: list[str]
    explanation: str
    error: str | None


class ArrivalEstimates(BaseModel):
    currency: str = Field(examples=["USD"])
    corridor: str = Field(examples=["INR-USD"])
    initiated_at: str = Field(description="The start time used, ISO 8601 with offset.")
    provider_timezone: Literal["Asia/Kolkata"]
    results: list[ProviderArrival] = Field(
        description="Estimated providers first (earliest expected arrival), then insufficient data, then errors.")
    earliest_expected_provider_id: str | None
    history_source: str = Field(description="Where the settlement history comes from. All synthetic.")
    history_rows_rejected: int
    history_rows_not_credited: int
    calendar_note: str = Field(description="Show to the user: no holidays are configured.")
    guaranteed: Literal[False] = Field(description="Estimates are never a delivery promise.")


class ArrivalErrorDetail(BaseModel):
    code: Literal["INVALID_REQUEST", "UNSUPPORTED_CURRENCY", "ARRIVAL_DATA_UNAVAILABLE"]
    message: str


class ArrivalErrorResponse(BaseModel):
    error: ArrivalErrorDetail
