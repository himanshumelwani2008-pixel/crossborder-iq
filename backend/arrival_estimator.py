"""Payment arrival estimator for CrossBorder IQ (Backend A, Module 2).

Answers: "If I start this payment now through this provider, when is the
beneficiary likely to receive the money?"

How an estimate is made:

1. The initiation time is converted to the provider's timezone.
2. The provider's cutoff time, business weekdays and holidays give the
   **processing date** (see ``backend.arrival_calendar``).
3. The provider's historical settlement durations for the same corridor
   give the 10th, 50th and 90th nearest-rank percentiles, in business days
   (see ``backend.arrival_history``).
4. Each duration is counted forward in business days from the processing
   date, giving the earliest, expected and latest arrival dates.

With no usable history, the result says ``INSUFFICIENT_DATA`` and gives no
dates, rather than guessing. Every estimate includes a plain-language
explanation and is an estimate, never a guarantee. The module calls no
external services, and all providers and histories are synthetic.

This module does not calculate costs; that is ``backend.cost_engine``
(Module 1).
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, datetime, timezone
from typing import Optional

from backend.arrival_calendar import (
    add_business_days,
    load_timezone,
    non_business_day_reason,
    processing_date_for,
    skipped_days,
    validate_calendar,
)
from backend.arrival_history import (
    PERCENTILE_METHOD,
    ProviderDurations,
    nearest_rank_percentile,
    select_durations,
    validate_corridor,
)
from backend.arrival_models import (
    ArrivalComparison,
    ArrivalEstimate,
    ArrivalStatus,
    DataQuality,
    EstimationSettings,
    ProviderArrivalConfig,
    ProviderArrivalResult,
    SettlementObservation,
)

__all__ = [
    "DEFAULT_SETTINGS",
    "validate_provider_arrival_config",
    "validate_estimation_settings",
    "resolve_initiation_time",
    "estimate_arrival",
    "compare_arrivals",
]

#: Default window: 10th, 50th and 90th percentiles; HIGH ≥ 30, MEDIUM ≥ 10.
DEFAULT_SETTINGS = EstimationSettings()

_MEDIAN_PERCENTILE = 50
_DISCLAIMER = (
    "This is a statistical estimate from historical (synthetic) data, "
    "not a guaranteed arrival date."
)


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------


def validate_provider_arrival_config(provider: ProviderArrivalConfig) -> None:
    """Check that a provider's calendar can be used.

    Rules:
        * ``provider_name`` is not empty.
        * ``timezone`` is a known IANA timezone.
        * ``cutoff_time`` has no tzinfo (it is read in ``timezone``).
        * ``business_weekdays`` is not empty and only contains 0–6.
        * ``supported_corridors``, if given, is not empty and every entry
          is a valid corridor such as ``"INR-USD"``.

    The first four rules are ``backend.arrival_calendar.validate_calendar``.

    Raises:
        ValueError: If any rule is broken. The message says which one.
    """
    validate_calendar(provider)
    name = provider.provider_name.strip()
    if provider.supported_corridors is not None:
        if not provider.supported_corridors:
            raise ValueError(
                f"{name}: supported_corridors must contain at least one corridor, "
                "or be None for no restriction."
            )
        for corridor in sorted(provider.supported_corridors):
            validate_corridor(corridor)


def validate_estimation_settings(settings: EstimationSettings) -> None:
    """Check the percentile and data-quality settings.

    Rules:
        * ``1 <= lower_percentile <= expected_percentile <= upper_percentile <= 100``.
        * ``1 <= medium_quality_min_samples <= high_quality_min_samples``.

    Raises:
        ValueError: If any rule is broken.
    """
    if not isinstance(settings, EstimationSettings):
        raise ValueError("settings must be an EstimationSettings object.")
    lower = settings.lower_percentile
    expected = settings.expected_percentile
    upper = settings.upper_percentile
    if not 1 <= lower <= expected <= upper <= 100:
        raise ValueError(
            "Percentiles must satisfy 1 <= lower <= expected <= upper <= 100, "
            f"got lower={lower}, expected={expected}, upper={upper}."
        )
    medium = settings.medium_quality_min_samples
    high = settings.high_quality_min_samples
    if not 1 <= medium <= high:
        raise ValueError(
            "Data-quality thresholds must satisfy 1 <= medium <= high, "
            f"got medium={medium}, high={high}."
        )


def _validate_history(history: object) -> Sequence[SettlementObservation]:
    if isinstance(history, (str, bytes)) or not isinstance(history, Sequence):
        raise ValueError(
            "history must be a list of SettlementObservation objects "
            "(it may be empty)."
        )
    for observation in history:
        if not isinstance(observation, SettlementObservation):
            raise ValueError("history must contain SettlementObservation objects.")
    return history


def _check_corridor_supported(
    provider: ProviderArrivalConfig, corridor: Optional[str]
) -> None:
    supported = provider.supported_corridors
    if corridor is not None and supported is not None and corridor not in supported:
        raise ValueError(
            f"{provider.provider_name.strip()}: corridor {corridor!r} is not "
            f"supported. Supported corridors: {', '.join(sorted(supported))}."
        )


def resolve_initiation_time(
    initiated_at: datetime, initiation_timezone: Optional[str] = None
) -> datetime:
    """Return a timezone-aware initiation time.

    * An aware ``initiated_at`` is returned unchanged; do not also pass
      ``initiation_timezone``.
    * A naive ``initiated_at`` (no tzinfo) is only accepted together with
      ``initiation_timezone``, an IANA name such as ``"Asia/Kolkata"``.
      Local times that do not exist (skipped by a daylight-saving change)
      or that happen twice (repeated by one) are rejected, because their
      meaning is unclear; pass an aware datetime for those.

    The computer's own timezone is never used.

    Raises:
        ValueError: For a naive time without a timezone, both kinds of
            timezone at once, or an unclear local time.
    """
    if isinstance(initiated_at, date) and not isinstance(initiated_at, datetime):
        raise ValueError("initiated_at must be a datetime, not a date.")
    if not isinstance(initiated_at, datetime):
        raise ValueError("initiated_at must be a datetime.")
    is_aware = initiated_at.tzinfo is not None and initiated_at.utcoffset() is not None

    if initiation_timezone is None:
        if not is_aware:
            raise ValueError(
                "initiated_at has no timezone. Pass a timezone-aware datetime, "
                "or pass initiation_timezone such as 'Asia/Kolkata'."
            )
        return initiated_at
    if is_aware:
        raise ValueError(
            "initiated_at already has a timezone; do not also pass initiation_timezone."
        )

    zone = load_timezone(initiation_timezone, "initiation_timezone")
    aware = initiated_at.replace(tzinfo=zone, fold=0)
    try:
        round_trip = aware.astimezone(timezone.utc).astimezone(zone)
    except OverflowError:
        raise ValueError(
            f"{initiated_at.isoformat()} is outside the supported date range "
            f"in {initiation_timezone}."
        ) from None
    if round_trip.replace(tzinfo=None) != initiated_at.replace(fold=0):
        raise ValueError(
            f"{initiated_at.isoformat()} does not exist in {initiation_timezone} "
            "(the clocks skip it for daylight saving). Pass an aware datetime."
        )
    if aware.utcoffset() != aware.replace(fold=1).utcoffset():
        raise ValueError(
            f"{initiated_at.isoformat()} happens twice in {initiation_timezone} "
            "(the clocks repeat it for daylight saving). Pass an aware datetime."
        )
    return aware


# ---------------------------------------------------------------------------
# Explanation helpers
# ---------------------------------------------------------------------------


def _day(value: date) -> str:
    return value.strftime("%a %d %b %Y")


def _ordinal(number: int) -> str:
    if 10 <= number % 100 <= 20:
        suffix = "th"
    else:
        suffix = {1: "st", 2: "nd", 3: "rd"}.get(number % 10, "th")
    return f"{number}{suffix}"


def _plural_days(count: int) -> str:
    return f"{count} business day" if count == 1 else f"{count} business days"


def _corridor_text(corridor: Optional[str]) -> str:
    return f"corridor {corridor}" if corridor is not None else "records without a corridor"


def _list_skipped(days: list[tuple[date, str]]) -> str:
    return "; ".join(f"{_day(day)} ({reason})" for day, reason in days)


def _explain_processing(
    provider: ProviderArrivalConfig, local: datetime, processing: date
) -> str:
    name = provider.provider_name.strip()
    cutoff = provider.cutoff_time.strftime("%H:%M")
    when = f"{_day(local.date())} {local.strftime('%H:%M %Z')}"
    opening = f"Initiated {when} ({provider.timezone}, {name}'s timezone)."
    if processing == local.date():
        return (
            f"{opening} That is before the {cutoff} cutoff on a business day, "
            f"so processing starts the same day, {_day(processing)}."
        )
    reason = non_business_day_reason(local.date(), provider)
    if reason is None:
        cause = f"That is at or after the {cutoff} cutoff"
    else:
        cause = f"{_day(local.date())} is not a business day ({reason})"
    text = f"{opening} {cause}, so processing starts on the next business day, {_day(processing)}."
    skipped = skipped_days(local.date(), processing, provider)
    if skipped:
        text += f" Non-business days skipped: {_list_skipped(skipped)}."
    return text


# ---------------------------------------------------------------------------
# Estimation
# ---------------------------------------------------------------------------


def _data_quality(sample_count: int, settings: EstimationSettings) -> DataQuality:
    if sample_count >= settings.high_quality_min_samples:
        return DataQuality.HIGH
    if sample_count >= settings.medium_quality_min_samples:
        return DataQuality.MEDIUM
    if sample_count >= 1:
        return DataQuality.LOW
    return DataQuality.NONE


def _rejected_warning(rejected_count: int) -> list[str]:
    """The warning about excluded records, or nothing if none were excluded."""
    if not rejected_count:
        return []
    verb = "records were" if rejected_count != 1 else "record was"
    return [f"{rejected_count} matching historical {verb} excluded as invalid."]


def _warnings(
    selected: ProviderDurations, quality: DataQuality, settings: EstimationSettings
) -> tuple[str, ...]:
    count = len(selected.durations)
    warnings: list[str] = []
    if quality is DataQuality.LOW:
        warnings.append(
            f"Only {count} historical record{'s' if count != 1 else ''} "
            f"(fewer than {settings.medium_quality_min_samples}): the estimate "
            "has low statistical confidence."
        )
    if count == 1:
        warnings.append(
            "A single record gives the same earliest, expected and latest date; "
            "the real spread of arrival times is unknown."
        )
    warnings.extend(_rejected_warning(selected.rejected_count))
    return tuple(warnings)


def _insufficient_estimate(
    provider: ProviderArrivalConfig,
    initiated_at: datetime,
    local: datetime,
    processing: date,
    corridor: Optional[str],
    selected: ProviderDurations,
    settings: EstimationSettings,
) -> ArrivalEstimate:
    name = provider.provider_name.strip()
    lines = [
        _explain_processing(provider, local, processing),
        f"No usable historical records were found for {name} on "
        f"{_corridor_text(corridor)}, so no arrival date is estimated.",
    ]
    other = sorted(
        "(no corridor)" if c is None else c
        for c in selected.available_corridors
        if c != corridor
    )
    if other:
        lines.append(f"{name} does have records for: {', '.join(other)}.")
    warnings = ["Insufficient historical data: no arrival estimate is available."]
    warnings.extend(_rejected_warning(selected.rejected_count))
    return ArrivalEstimate(
        provider_name=provider.provider_name,
        status=ArrivalStatus.INSUFFICIENT_DATA,
        initiated_at=initiated_at,
        initiated_at_provider_time=local,
        processing_date=processing,
        corridor=corridor,
        earliest_arrival=None,
        expected_arrival=None,
        latest_arrival=None,
        sample_count=0,
        rejected_sample_count=selected.rejected_count,
        lower_settlement_business_days=None,
        median_settlement_business_days=None,
        expected_settlement_business_days=None,
        upper_settlement_business_days=None,
        lower_percentile=settings.lower_percentile,
        expected_percentile=settings.expected_percentile,
        upper_percentile=settings.upper_percentile,
        percentile_method=PERCENTILE_METHOD,
        data_quality=DataQuality.NONE,
        warnings=tuple(warnings),
        explanation=" ".join(lines),
    )


def estimate_arrival(
    initiated_at: datetime,
    provider: ProviderArrivalConfig,
    history: Sequence[SettlementObservation],
    corridor: Optional[str] = None,
    settings: EstimationSettings = DEFAULT_SETTINGS,
    initiation_timezone: Optional[str] = None,
) -> ArrivalEstimate:
    """Estimate when a payment through one provider is likely to arrive.

    Args:
        initiated_at: When the payment is started. Must be timezone-aware,
            unless ``initiation_timezone`` is given (see
            ``resolve_initiation_time``).
        provider: The provider's cutoff time, timezone and calendar.
        history: Historical observations. Only this provider's records for
            exactly this corridor are used. May be empty.
        corridor: Corridor such as ``"INR-USD"``, or ``None`` to use only
            records without a corridor.
        settings: Percentiles and data-quality thresholds.
        initiation_timezone: IANA timezone for a naive ``initiated_at``.

    Returns:
        An ``ArrivalEstimate``. If no usable history matches, its status is
        ``INSUFFICIENT_DATA`` and its arrival fields are ``None``.

    Raises:
        ValueError: If any input is invalid.
    """
    validate_estimation_settings(settings)
    validate_provider_arrival_config(provider)
    checked_history = _validate_history(history)
    if corridor is not None:
        validate_corridor(corridor)
    _check_corridor_supported(provider, corridor)
    aware = resolve_initiation_time(initiated_at, initiation_timezone)

    local, processing = processing_date_for(aware, provider)
    selected = select_durations(checked_history, provider.provider_name, corridor)
    if not selected.durations:
        return _insufficient_estimate(
            provider, aware, local, processing, corridor, selected, settings
        )

    durations = selected.durations
    lower = nearest_rank_percentile(durations, settings.lower_percentile)
    median = nearest_rank_percentile(durations, _MEDIAN_PERCENTILE)
    expected = nearest_rank_percentile(durations, settings.expected_percentile)
    upper = nearest_rank_percentile(durations, settings.upper_percentile)

    earliest_date = add_business_days(processing, lower, provider)
    expected_date = add_business_days(processing, expected, provider)
    latest_date = add_business_days(processing, upper, provider)

    quality = _data_quality(len(durations), settings)
    explanation = _explain_estimate(
        provider, local, processing, corridor, settings, len(durations),
        (lower, expected, upper), (earliest_date, expected_date, latest_date),
    )
    return ArrivalEstimate(
        provider_name=provider.provider_name,
        status=ArrivalStatus.ESTIMATED,
        initiated_at=aware,
        initiated_at_provider_time=local,
        processing_date=processing,
        corridor=corridor,
        earliest_arrival=earliest_date,
        expected_arrival=expected_date,
        latest_arrival=latest_date,
        sample_count=len(durations),
        rejected_sample_count=selected.rejected_count,
        lower_settlement_business_days=lower,
        median_settlement_business_days=median,
        expected_settlement_business_days=expected,
        upper_settlement_business_days=upper,
        lower_percentile=settings.lower_percentile,
        expected_percentile=settings.expected_percentile,
        upper_percentile=settings.upper_percentile,
        percentile_method=PERCENTILE_METHOD,
        data_quality=quality,
        warnings=_warnings(selected, quality, settings),
        explanation=explanation,
    )


def _explain_estimate(
    provider: ProviderArrivalConfig,
    local: datetime,
    processing: date,
    corridor: Optional[str],
    settings: EstimationSettings,
    sample_count: int,
    durations: tuple[int, int, int],
    dates: tuple[date, date, date],
) -> str:
    name = provider.provider_name.strip()
    lower, expected, upper = durations
    earliest_date, expected_date, latest_date = dates
    record_word = "record" if sample_count == 1 else "records"
    lines = [
        _explain_processing(provider, local, processing),
        f"Based on {sample_count} historical {record_word} for {name} on "
        f"{_corridor_text(corridor)}, settlement took {_plural_days(lower)} at the "
        f"{_ordinal(settings.lower_percentile)} percentile, {_plural_days(expected)} at "
        f"the {_ordinal(settings.expected_percentile)} and {_plural_days(upper)} at the "
        f"{_ordinal(settings.upper_percentile)} ({PERCENTILE_METHOD} method).",
        f"Counting business days from the processing date gives an expected "
        f"arrival of {_day(expected_date)}, within a window from "
        f"{_day(earliest_date)} to {_day(latest_date)}.",
    ]
    skipped = skipped_days(processing, latest_date, provider)
    if skipped:
        lines.append(f"Non-business days skipped: {_list_skipped(skipped)}.")
    lines.append(_DISCLAIMER)
    return " ".join(lines)


# ---------------------------------------------------------------------------
# Comparison
# ---------------------------------------------------------------------------


def _check_providers(providers: object) -> Sequence[ProviderArrivalConfig]:
    if isinstance(providers, (str, bytes)) or not isinstance(providers, Sequence):
        raise ValueError("providers must be a list of ProviderArrivalConfig objects.")
    if not providers:
        raise ValueError("At least one provider configuration is required.")
    seen: set[str] = set()
    for provider in providers:
        if not isinstance(provider, ProviderArrivalConfig):
            raise ValueError("providers must contain ProviderArrivalConfig objects.")
        key = provider.provider_name.strip().casefold()
        if not key:
            continue  # reported as that provider's own error
        if key in seen:
            raise ValueError(
                f"Duplicate provider name: {provider.provider_name.strip()!r}. "
                "Each provider must have a unique name."
            )
        seen.add(key)
    return providers


def _rank_key(result: ProviderArrivalResult) -> tuple[int, date, date, str, str]:
    """Sort key: estimated first, then by dates, then by name."""
    group = {
        ArrivalStatus.ESTIMATED: 0,
        ArrivalStatus.INSUFFICIENT_DATA: 1,
        ArrivalStatus.ERROR: 2,
    }[result.status]
    expected = latest = date.max
    if result.estimate is not None and result.estimate.expected_arrival is not None:
        expected = result.estimate.expected_arrival
        latest = result.estimate.latest_arrival or date.max
    name = result.provider_name.strip()
    return (group, expected, latest, name.casefold(), name)


def compare_arrivals(
    initiated_at: datetime,
    providers: Sequence[ProviderArrivalConfig],
    history: Sequence[SettlementObservation],
    corridor: Optional[str] = None,
    settings: EstimationSettings = DEFAULT_SETTINGS,
    initiation_timezone: Optional[str] = None,
) -> ArrivalComparison:
    """Estimate arrival for several providers and rank them.

    Each provider is estimated on its own. A provider with no history
    gets an ``INSUFFICIENT_DATA`` entry, and a provider with an invalid
    configuration (or that does not support ``corridor``) gets an
    ``ERROR`` entry with the message. Neither stops the other providers'
    estimates.

    Ranking: estimated providers by earliest expected arrival, then
    earliest latest arrival, then name (A–Z, ignoring case); then
    insufficient-data providers; then errors. The first provider is the
    one *expected* to arrive first, which is not a guarantee.

    Raises:
        ValueError: For problems with the shared inputs: an empty or
            duplicate provider list, an invalid initiation time, history,
            corridor format or settings.
    """
    validate_estimation_settings(settings)
    checked_providers = _check_providers(providers)
    checked_history = _validate_history(history)
    if corridor is not None:
        validate_corridor(corridor)
    aware = resolve_initiation_time(initiated_at, initiation_timezone)

    results: list[ProviderArrivalResult] = []
    for index, provider in enumerate(checked_providers):
        try:
            estimate = estimate_arrival(aware, provider, checked_history, corridor, settings)
        except ValueError as error:
            results.append(
                ProviderArrivalResult(
                    provider.provider_name, index, ArrivalStatus.ERROR, None, str(error)
                )
            )
            continue
        results.append(
            ProviderArrivalResult(
                provider.provider_name, index, estimate.status, estimate, None
            )
        )

    ranked = tuple(sorted(results, key=_rank_key))
    first = ranked[0]
    return ArrivalComparison(
        initiated_at=aware,
        corridor=corridor,
        results=ranked,
        earliest_expected_provider=(
            first.provider_name if first.status is ArrivalStatus.ESTIMATED else None
        ),
    )
