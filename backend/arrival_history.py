"""Historical settlement records for the arrival estimator.

This module:

* reads raw records (for example rows from a CSV supplied by the Data
  team) into validated ``SettlementObservation`` objects, rejecting bad
  rows with a reason instead of guessing;
* selects the observations that match one provider and corridor; and
* calculates nearest-rank percentiles.

No records are built in. All settlement data in CrossBorder IQ is
synthetic.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import Optional

from backend.arrival_calendar import (
    business_days_between,
    is_business_day,
    validate_calendar,
)
from backend.arrival_models import (
    ProviderArrivalConfig,
    RejectedRecord,
    SettlementHistory,
    SettlementObservation,
)

__all__ = [
    "MAX_SETTLEMENT_BUSINESS_DAYS",
    "PERCENTILE_METHOD",
    "validate_corridor",
    "validate_observation",
    "parse_settlement_records",
    "nearest_rank_percentile",
    "select_durations",
    "ProviderDurations",
]

#: Sanity limit: a duration longer than this (about one year of business
#: days) is treated as a data error rather than a real settlement time.
MAX_SETTLEMENT_BUSINESS_DAYS = 250

#: Name of the percentile method, reported in every estimate.
PERCENTILE_METHOD = "nearest-rank"

_CORRIDOR = re.compile(r"([A-Z]{3})-([A-Z]{3})")
_DIGITS = re.compile(r"-?[0-9]+")
_ISO_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")


def _name_key(name: str) -> str:
    """Provider names are matched ignoring case and surrounding spaces."""
    return name.strip().casefold()


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------


def validate_corridor(corridor: object) -> str:
    """Return ``corridor`` if it looks like ``"INR-USD"``, else raise ValueError.

    A corridor is two different three-letter uppercase currency codes
    joined by a hyphen: source currency, then destination currency.
    """
    if not isinstance(corridor, str):
        raise ValueError(
            f"corridor must be text such as 'INR-USD', got {type(corridor).__name__}."
        )
    match = _CORRIDOR.fullmatch(corridor)
    if match is None or match.group(1) == match.group(2):
        raise ValueError(
            "corridor must be two different three-letter uppercase currency "
            f"codes joined by '-', such as 'INR-USD', got {corridor!r}."
        )
    return corridor


def validate_observation(observation: SettlementObservation) -> None:
    """Check one observation's values.

    Rules:
        * ``provider_name`` is not empty.
        * ``settlement_business_days`` is from 0 to
          ``MAX_SETTLEMENT_BUSINESS_DAYS``.
        * ``corridor``, if given, is valid (see ``validate_corridor``).

    Raises:
        ValueError: If any rule is broken.
    """
    if not isinstance(observation, SettlementObservation):
        raise ValueError("history must contain SettlementObservation objects.")
    if not observation.provider_name.strip():
        raise ValueError("provider_name must not be empty.")
    days = observation.settlement_business_days
    if days < 0:
        raise ValueError(f"settlement_business_days cannot be negative, got {days}.")
    if days > MAX_SETTLEMENT_BUSINESS_DAYS:
        raise ValueError(
            f"settlement_business_days {days} is above the sanity limit of "
            f"{MAX_SETTLEMENT_BUSINESS_DAYS}."
        )
    if observation.corridor is not None:
        validate_corridor(observation.corridor)


# ---------------------------------------------------------------------------
# Reading raw records
# ---------------------------------------------------------------------------


def _is_blank(value: object) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def _read_whole_number(value: object, field_name: str) -> int:
    """Read an int, or a string of digits such as "3" (as found in CSV files)."""
    if isinstance(value, bool):
        raise ValueError(f"{field_name} must be a whole number, got {value!r}.")
    if isinstance(value, int):
        return value
    if isinstance(value, str) and _DIGITS.fullmatch(value.strip()):
        return int(value.strip())
    raise ValueError(f"{field_name} must be a whole number, got {value!r}.")


def _read_date(value: object, field_name: str) -> date:
    """Read a ``date`` or text in exactly the form ``YYYY-MM-DD``.

    Other ISO forms that Python would accept, such as ``20260105`` or the
    week date ``2026-W02-3``, are rejected so that only the documented
    format is used.
    """
    if isinstance(value, datetime):
        raise ValueError(f"{field_name} must be a date without a time, got {value!r}.")
    if isinstance(value, date):
        return value
    if isinstance(value, str) and _ISO_DATE.fullmatch(value.strip()):
        try:
            return date.fromisoformat(value.strip())
        except ValueError:  # for example 2026-02-30
            pass
    raise ValueError(f"{field_name} must be a date in YYYY-MM-DD form, got {value!r}.")


def _duration_from_dates(
    record: Mapping[str, object],
    provider_name: str,
    calendars: Mapping[str, ProviderArrivalConfig],
) -> int:
    """Turn processing_date and arrival_date into business days."""
    processing = _read_date(record.get("processing_date"), "processing_date")
    arrival = _read_date(record.get("arrival_date"), "arrival_date")
    calendar = calendars.get(_name_key(provider_name))
    if calendar is None:
        raise ValueError(
            f"no calendar was supplied for provider {provider_name!r}, so its "
            "dates cannot be converted to business days."
        )
    if arrival < processing:
        raise ValueError(
            f"arrival_date {arrival.isoformat()} is before processing_date "
            f"{processing.isoformat()}."
        )
    if not is_business_day(processing, calendar):
        raise ValueError(
            f"processing_date {processing.isoformat()} is not a business day "
            f"for {provider_name!r}."
        )
    return business_days_between(processing, arrival, calendar)


def _read_record(
    record: object, calendars: Mapping[str, ProviderArrivalConfig]
) -> SettlementObservation:
    """Turn one raw record into a validated observation, or raise ValueError."""
    if not isinstance(record, Mapping):
        raise ValueError("record must be a mapping (dict) of field names to values.")

    provider_name = record.get("provider_name")
    if _is_blank(provider_name) or not isinstance(provider_name, str):
        raise ValueError("provider_name is missing.")

    corridor_value = record.get("corridor")
    corridor = None if _is_blank(corridor_value) else validate_corridor(corridor_value)

    has_duration = not _is_blank(record.get("settlement_business_days"))
    has_dates = not (
        _is_blank(record.get("processing_date")) and _is_blank(record.get("arrival_date"))
    )
    if not has_duration and not has_dates:
        raise ValueError(
            "settlement duration is missing: give settlement_business_days, "
            "or processing_date and arrival_date."
        )

    given = (
        _read_whole_number(record.get("settlement_business_days"), "settlement_business_days")
        if has_duration
        else None
    )
    if has_dates:
        duration = _duration_from_dates(record, provider_name, calendars)
        if given is not None and given != duration:
            raise ValueError(
                f"settlement_business_days ({given}) does not match the "
                f"dates, which give {duration} business days."
            )
    elif given is not None:
        duration = given
    else:  # not reachable: the "missing" check above already raised
        raise ValueError("settlement duration is missing.")

    observation = SettlementObservation(
        provider_name=provider_name.strip(),
        settlement_business_days=duration,
        corridor=corridor,
        record_id=_record_id(record),
    )
    validate_observation(observation)
    return observation


def _record_id(record: Mapping[str, object]) -> Optional[str]:
    value = record.get("record_id")
    if isinstance(value, bool) or _is_blank(value):
        return None
    if isinstance(value, (str, int)):
        return str(value).strip()
    return None


def _calendars_by_name(
    providers: Sequence[ProviderArrivalConfig],
) -> dict[str, ProviderArrivalConfig]:
    """Validate the calendars and index them by name; reject duplicates."""
    if isinstance(providers, (str, bytes)) or not isinstance(providers, Sequence):
        raise ValueError("providers must be a list of ProviderArrivalConfig objects.")
    calendars: dict[str, ProviderArrivalConfig] = {}
    for provider in providers:
        validate_calendar(provider)
        key = _name_key(provider.provider_name)
        if key in calendars:
            raise ValueError(
                f"Duplicate provider calendar name: {provider.provider_name.strip()!r}. "
                "Each provider calendar must have a unique name."
            )
        calendars[key] = provider
    return calendars


def parse_settlement_records(
    records: Iterable[object],
    providers: Sequence[ProviderArrivalConfig] = (),
) -> SettlementHistory:
    """Validate raw historical records and report which were rejected.

    Each record is a mapping (for example a row from ``csv.DictReader``)
    with these keys:

    * ``provider_name`` (required)
    * ``corridor`` (optional, such as ``"INR-USD"``)
    * ``record_id`` (optional)
    * ``settlement_business_days`` (a whole number of business days), and/or
      ``processing_date`` and ``arrival_date`` (exactly ``YYYY-MM-DD``, or
      ``datetime.date`` objects). Dates are converted using the matching
      provider's calendar from ``providers``.

    A bad record is never repaired or turned into zero: it is listed in
    ``rejected`` with its position and reason. Other keys are ignored.

    Raises:
        ValueError: If ``records`` is not a collection of records, or
            ``providers`` contains an invalid calendar (see
            ``validate_calendar``) or two calendars with the same name
            (ignoring case and surrounding spaces).
    """
    if records is None or isinstance(records, (str, bytes, Mapping)):
        raise ValueError("records must be a list of record mappings.")
    calendars = _calendars_by_name(providers)

    observations: list[SettlementObservation] = []
    rejected: list[RejectedRecord] = []
    for index, record in enumerate(records):
        try:
            observations.append(_read_record(record, calendars))
        except ValueError as error:
            record_id = _record_id(record) if isinstance(record, Mapping) else None
            rejected.append(RejectedRecord(index, str(error), record_id))
    return SettlementHistory(tuple(observations), tuple(rejected))


# ---------------------------------------------------------------------------
# Selecting and summarising durations
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ProviderDurations:
    """The durations available for one provider and corridor.

    Attributes:
        durations: Valid durations for the provider and corridor, sorted.
        rejected_count: Matching observations excluded as invalid.
        available_corridors: Every corridor label seen in this provider's
            valid observations (``None`` for records without one).
    """

    durations: tuple[int, ...]
    rejected_count: int
    available_corridors: frozenset[Optional[str]]


def select_durations(
    history: Sequence[SettlementObservation],
    provider_name: str,
    corridor: Optional[str],
) -> ProviderDurations:
    """Pick the valid durations for one provider and exactly one corridor.

    * Provider names match ignoring case and surrounding spaces. Another
      provider's records are never used.
    * Corridors must match exactly. ``corridor=None`` selects only records
      without a corridor, so different corridors are never mixed.
    * Invalid observations are excluded and counted, never turned into 0.

    Raises:
        ValueError: If ``history`` contains something that is not a
            ``SettlementObservation``.
    """
    key = _name_key(provider_name)
    durations: list[int] = []
    rejected = 0
    corridors: set[Optional[str]] = set()
    for observation in history:
        if not isinstance(observation, SettlementObservation):
            raise ValueError("history must contain SettlementObservation objects.")
        if _name_key(observation.provider_name) != key:
            continue
        try:
            validate_observation(observation)
        except ValueError:
            if observation.corridor == corridor:
                rejected += 1
            continue
        corridors.add(observation.corridor)
        if observation.corridor == corridor:
            durations.append(observation.settlement_business_days)
    return ProviderDurations(tuple(sorted(durations)), rejected, frozenset(corridors))


def nearest_rank_percentile(sorted_values: Sequence[int], percentile: int) -> int:
    """Return the nearest-rank percentile of ``sorted_values``.

    The values do **not** need to be sorted: a sorted copy is used, and the
    caller's sequence is not changed. (The parameter keeps its original
    name so existing keyword calls still work.)

    Nearest-rank method: with ``n`` values sorted from smallest to largest,
    the ``P``-th percentile is the value at position ``ceil(P × n / 100)``
    (counting from 1). The result is always one of the observed values.
    The calculation uses whole numbers only, so it is exact.

    Examples with values ``[1, 2, 3, 4]`` (in any order): P10 → 1, P50 → 2,
    P90 → 4.

    Raises:
        ValueError: If there are no values or ``percentile`` is not 1–100.
    """
    if not sorted_values:
        raise ValueError("Cannot calculate a percentile of no values.")
    if isinstance(percentile, bool) or not isinstance(percentile, int) or not (
        1 <= percentile <= 100
    ):
        raise ValueError(f"percentile must be a whole number from 1 to 100, got {percentile!r}.")
    ordered = sorted(sorted_values)
    count = len(ordered)
    rank = -(-percentile * count // 100)  # ceil(percentile * count / 100)
    return ordered[rank - 1]
