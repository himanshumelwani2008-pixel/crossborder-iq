"""Data models for the CrossBorder IQ arrival estimator (Backend A, Module 2).

Like ``backend.cost_models``, these classes only hold data. They check
that each field has the right *type* as soon as an object is built.
Business rules are checked by separate ``validate_*`` functions:

* ``backend.arrival_calendar.validate_calendar``: name, timezone, cutoff
  time and business weekdays;
* ``backend.arrival_estimator.validate_provider_arrival_config``: the
  calendar checks plus supported corridors;
* ``backend.arrival_estimator.validate_estimation_settings``: percentile
  order and data-quality thresholds;
* ``backend.arrival_history.validate_observation`` and
  ``validate_corridor``: historical observations and corridor labels.

For code checked with ``mypy``, pass ``frozenset`` values to
``ProviderArrivalConfig`` (for example ``holidays=frozenset({date(2026, 1, 26)})``).
Lists, tuples and sets are also accepted at run time and converted.

All providers, calendars and settlement histories used with these models
in CrossBorder IQ are synthetic hackathon data, not real provider
performance. An arrival estimate is a statistical estimate, never a
guarantee.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time
from enum import StrEnum
from typing import Optional

#: Monday to Friday, using Python's weekday numbers (Monday = 0, Sunday = 6).
DEFAULT_BUSINESS_WEEKDAYS: frozenset[int] = frozenset({0, 1, 2, 3, 4})


def _require_text(value: object, field_name: str) -> None:
    """Raise ValueError unless ``value`` is a string."""
    if not isinstance(value, str):
        raise ValueError(
            f"{field_name} must be text (str), got {type(value).__name__}."
        )


def _require_whole_number(value: object, field_name: str) -> None:
    """Raise ValueError unless ``value`` is an int (bool is not accepted)."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(
            f"{field_name} must be a whole number (int), got {type(value).__name__}."
        )


def _require_optional_text(value: object, field_name: str) -> None:
    """Raise ValueError unless ``value`` is a string or None."""
    if value is not None:
        _require_text(value, field_name)


class ArrivalStatus(StrEnum):
    """Outcome of estimating one provider."""

    ESTIMATED = "estimated"
    """An arrival window was calculated from historical records."""

    INSUFFICIENT_DATA = "insufficient_data"
    """The inputs were valid, but no usable historical records matched."""

    ERROR = "error"
    """The provider's inputs were invalid (only used in comparisons)."""


class DataQuality(StrEnum):
    """How much historical evidence supports an estimate.

    Based only on the number of usable observations. The thresholds are
    set in ``EstimationSettings`` (defaults: HIGH ≥ 30, MEDIUM ≥ 10).
    """

    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    NONE = "none"


@dataclass(frozen=True)
class ProviderArrivalConfig:
    """Processing calendar of one provider (synthetic data).

    Attributes:
        provider_name: Display name, for example ``"Provider A"``.
        cutoff_time: Local time of day in ``timezone``. A payment initiated
            at or after this time is processed on the next business day.
            Must be a naive ``datetime.time`` (no tzinfo), for example
            ``time(15, 0)``.
        timezone: IANA timezone name, for example ``"Asia/Kolkata"``.
        business_weekdays: Weekday numbers on which the provider processes
            and settles payments (Monday = 0 … Sunday = 6).
            Default: Monday to Friday.
        holidays: Dates on which the provider does not process or settle
            payments. Supplied as configuration; nothing is built in.
        supported_corridors: Corridors this provider serves, such as
            ``{"INR-USD"}``. ``None`` means "not restricted".

    ``business_weekdays``, ``holidays`` and ``supported_corridors`` are
    typed as ``frozenset``; pass ``frozenset`` values in type-checked code.
    Lists, tuples and sets are also accepted at run time and stored as
    ``frozenset``, so the object stays read-only.
    """

    provider_name: str
    cutoff_time: time
    timezone: str
    business_weekdays: frozenset[int] = DEFAULT_BUSINESS_WEEKDAYS
    holidays: frozenset[date] = frozenset()
    supported_corridors: Optional[frozenset[str]] = None

    def __post_init__(self) -> None:
        _require_text(self.provider_name, "provider_name")
        if not isinstance(self.cutoff_time, time):
            raise ValueError(
                "cutoff_time must be a datetime.time such as time(15, 0), "
                f"got {type(self.cutoff_time).__name__}."
            )
        _require_text(self.timezone, "timezone")

        weekdays = _as_frozenset(self.business_weekdays, "business_weekdays")
        for day in weekdays:
            _require_whole_number(day, "business_weekdays entry")

        holidays = _as_frozenset(self.holidays, "holidays")
        for holiday in holidays:
            # datetime is a subclass of date, so it is rejected explicitly.
            if isinstance(holiday, datetime) or not isinstance(holiday, date):
                raise ValueError(
                    "holidays must contain datetime.date values such as "
                    f"date(2026, 1, 26), got {holiday!r}."
                )

        corridors: Optional[frozenset[object]] = None
        if self.supported_corridors is not None:
            corridors = _as_frozenset(self.supported_corridors, "supported_corridors")
            for corridor in corridors:
                _require_text(corridor, "supported_corridors entry")

        # The dataclass is frozen, so normalised values are stored this way.
        object.__setattr__(self, "business_weekdays", weekdays)
        object.__setattr__(self, "holidays", holidays)
        object.__setattr__(self, "supported_corridors", corridors)


def _as_frozenset(value: object, field_name: str) -> frozenset[object]:
    """Convert a list, tuple, set or frozenset into a frozenset."""
    if isinstance(value, (str, bytes)) or not isinstance(
        value, (list, tuple, set, frozenset)
    ):
        raise ValueError(
            f"{field_name} must be a collection such as a frozenset or list, "
            f"got {type(value).__name__}."
        )
    return frozenset(value)


@dataclass(frozen=True)
class SettlementObservation:
    """One historical (synthetic) payment and how long it took to settle.

    Attributes:
        provider_name: Provider that handled the payment.
        settlement_business_days: Business days from the processing date to
            the arrival date, counted on the provider's calendar.
            0 = arrived on the processing date; 1 = the next business day.
        corridor: Optional corridor label such as ``"INR-USD"``.
        record_id: Optional identifier from the source dataset.
    """

    provider_name: str
    settlement_business_days: int
    corridor: Optional[str] = None
    record_id: Optional[str] = None

    def __post_init__(self) -> None:
        _require_text(self.provider_name, "provider_name")
        _require_whole_number(self.settlement_business_days, "settlement_business_days")
        _require_optional_text(self.corridor, "corridor")
        _require_optional_text(self.record_id, "record_id")


@dataclass(frozen=True)
class RejectedRecord:
    """A historical record that could not be used, and why.

    Attributes:
        index: Position of the record in the input (0-based).
        reason: Plain-language reason it was rejected.
        record_id: The record's ``record_id`` if it had a readable one.
    """

    index: int
    reason: str
    record_id: Optional[str] = None


@dataclass(frozen=True)
class SettlementHistory:
    """Result of reading raw historical records.

    Attributes:
        observations: Records that passed validation.
        rejected: Records that failed validation, with reasons.
    """

    observations: tuple[SettlementObservation, ...]
    rejected: tuple[RejectedRecord, ...]

    @property
    def usable_count(self) -> int:
        """Number of usable observations."""
        return len(self.observations)

    @property
    def rejected_count(self) -> int:
        """Number of rejected records."""
        return len(self.rejected)


@dataclass(frozen=True)
class EstimationSettings:
    """How historical durations are turned into an arrival window.

    Percentiles are whole numbers from 1 to 100 and use the nearest-rank
    method (see ``docs/arrival_estimator.md``).

    Attributes:
        lower_percentile: Percentile for the earliest arrival (default 10).
        expected_percentile: Percentile for the expected arrival (default 50).
        upper_percentile: Percentile for the latest arrival (default 90).
        medium_quality_min_samples: Fewest observations for MEDIUM quality.
        high_quality_min_samples: Fewest observations for HIGH quality.
    """

    lower_percentile: int = 10
    expected_percentile: int = 50
    upper_percentile: int = 90
    medium_quality_min_samples: int = 10
    high_quality_min_samples: int = 30

    def __post_init__(self) -> None:
        _require_whole_number(self.lower_percentile, "lower_percentile")
        _require_whole_number(self.expected_percentile, "expected_percentile")
        _require_whole_number(self.upper_percentile, "upper_percentile")
        _require_whole_number(self.medium_quality_min_samples, "medium_quality_min_samples")
        _require_whole_number(self.high_quality_min_samples, "high_quality_min_samples")


@dataclass(frozen=True)
class ArrivalEstimate:
    """Estimated arrival of one payment through one provider.

    When ``status`` is ``INSUFFICIENT_DATA`` every arrival and duration
    field is ``None``: no date is invented without evidence.

    Attributes:
        provider_name: Provider name exactly as configured.
        status: ``ESTIMATED`` or ``INSUFFICIENT_DATA``.
        initiated_at: Initiation time as a timezone-aware datetime. If an
            aware datetime was passed, it is that value unchanged. If a naive
            datetime was passed with ``initiation_timezone``, it is that
            local time with the timezone attached.
        initiated_at_provider_time: The same moment in the provider's timezone.
        processing_date: First date the provider processes the payment.
        corridor: Corridor used to select history, or ``None``.
        earliest_arrival: Arrival date at the lower percentile.
        expected_arrival: Arrival date at the expected percentile.
        latest_arrival: Arrival date at the upper percentile.
        sample_count: Usable historical observations for this provider/corridor.
        rejected_sample_count: Matching observations excluded as invalid.
        lower_settlement_business_days: Duration at the lower percentile.
        median_settlement_business_days: Duration at the 50th percentile.
        expected_settlement_business_days: Duration at the expected percentile.
        upper_settlement_business_days: Duration at the upper percentile.
        lower_percentile: Percentile used for ``earliest_arrival``.
        expected_percentile: Percentile used for ``expected_arrival``.
        upper_percentile: Percentile used for ``latest_arrival``.
        percentile_method: Name of the percentile method.
        data_quality: Evidence level, from the sample count.
        warnings: Limitations the user should see.
        explanation: Plain-language explanation of the estimate.
    """

    provider_name: str
    status: ArrivalStatus
    initiated_at: datetime
    initiated_at_provider_time: datetime
    processing_date: date
    corridor: Optional[str]
    earliest_arrival: Optional[date]
    expected_arrival: Optional[date]
    latest_arrival: Optional[date]
    sample_count: int
    rejected_sample_count: int
    lower_settlement_business_days: Optional[int]
    median_settlement_business_days: Optional[int]
    expected_settlement_business_days: Optional[int]
    upper_settlement_business_days: Optional[int]
    lower_percentile: int
    expected_percentile: int
    upper_percentile: int
    percentile_method: str
    data_quality: DataQuality
    warnings: tuple[str, ...]
    explanation: str


@dataclass(frozen=True)
class ProviderArrivalResult:
    """One provider's entry in an arrival comparison.

    Exactly one of ``estimate`` and ``error`` is set.

    Attributes:
        provider_name: Provider name exactly as configured.
        input_index: Position of the provider in the input list (0-based).
        status: ``ESTIMATED``, ``INSUFFICIENT_DATA`` or ``ERROR``.
        estimate: The estimate, unless the provider's inputs were invalid.
        error: The validation message, if the provider's inputs were invalid.
    """

    provider_name: str
    input_index: int
    status: ArrivalStatus
    estimate: Optional[ArrivalEstimate]
    error: Optional[str]


@dataclass(frozen=True)
class ArrivalComparison:
    """Arrival estimates for several providers, ranked.

    Order of ``results``: estimated providers first (earliest expected
    arrival, then earliest latest arrival, then name A–Z ignoring case),
    then providers with insufficient data, then providers with errors
    (each group by name). An earlier expected date is an estimate, not a
    guarantee that the payment arrives first.

    Attributes:
        initiated_at: Timezone-aware initiation time used for every provider
            (resolved the same way as ``ArrivalEstimate.initiated_at``).
        corridor: Corridor used to select history, or ``None``.
        results: One entry per provider, ranked as described above.
        earliest_expected_provider: Name of the first estimated provider,
            or ``None`` if no provider could be estimated.
    """

    initiated_at: datetime
    corridor: Optional[str]
    results: tuple[ProviderArrivalResult, ...]
    earliest_expected_provider: Optional[str]
