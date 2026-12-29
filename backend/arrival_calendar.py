"""Business-day calendar and cutoff rules for the arrival estimator.

Every function here works on one provider's calendar:

* its timezone (an IANA name, used through the standard-library
  ``zoneinfo``),
* its business weekdays (Monday = 0 … Sunday = 6), and
* its configured holidays.

A *business day* is a date whose weekday is a business weekday and which
is not a holiday.

Settlement convention: a duration of ``n`` business days means the
payment arrives on the ``n``-th business day **after** the processing
date. ``n = 0`` means it arrives on the processing date itself.

Every public function checks the calendar it is given and raises a clear
``ValueError`` for an unusable one (for example no business weekdays),
instead of looping or failing with an unrelated error.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from backend.arrival_models import ProviderArrivalConfig

__all__ = [
    "load_timezone",
    "validate_calendar",
    "provider_zone",
    "is_business_day",
    "non_business_day_reason",
    "next_business_day",
    "processing_date_for",
    "add_business_days",
    "business_days_between",
    "skipped_days",
]

_ONE_DAY = timedelta(days=1)


def _day_after(day: date) -> date:
    """Return the next calendar day, or raise ValueError after 9999-12-31."""
    if day >= date.max:
        raise ValueError(
            f"Dates after {date.max.isoformat()} are not supported; this "
            "calculation would go past that date."
        )
    return day + _ONE_DAY


def load_timezone(name: str, label: str) -> ZoneInfo:
    """Return the ``ZoneInfo`` for an IANA name, or raise a clear ValueError.

    ``label`` names the value in the error message, for example
    ``"Provider A: timezone"``.

    Raises:
        ValueError: If ``name`` is not text, is empty, or is not a known
            IANA timezone. (A ``ZoneInfo`` object is not accepted: pass its
            name, such as ``"Asia/Kolkata"``.)
    """
    if not isinstance(name, str):
        raise ValueError(
            f"{label} must be text such as 'Asia/Kolkata' (an IANA timezone "
            f"name), got {type(name).__name__}."
        )
    if not name.strip():
        raise ValueError(f"{label} must not be empty.")
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        raise ValueError(
            f"{label} {name!r} is not a known IANA timezone such as "
            "'Asia/Kolkata'. (On Windows, run 'pip install tzdata'.)"
        ) from None


def _check_weekdays(provider: ProviderArrivalConfig, name: str) -> None:
    """Raise ValueError unless business_weekdays is non-empty and uses 0–6.

    This also guarantees that ``next_business_day`` finishes: with at least
    one valid business weekday and a finite holiday list, a business day
    is always found.
    """
    if not provider.business_weekdays:
        raise ValueError(f"{name}: business_weekdays must contain at least one day.")
    for day in sorted(provider.business_weekdays):
        if not 0 <= day <= 6:
            raise ValueError(
                f"{name}: business_weekdays must use 0 (Monday) to 6 (Sunday), got {day}."
            )


def _require_calendar_object(provider: object) -> ProviderArrivalConfig:
    if not isinstance(provider, ProviderArrivalConfig):
        raise ValueError("provider must be a ProviderArrivalConfig object.")
    return provider


def validate_calendar(provider: ProviderArrivalConfig) -> None:
    """Check the calendar part of a provider configuration.

    Rules:
        * ``provider_name`` is not empty.
        * ``timezone`` is a known IANA timezone.
        * ``cutoff_time`` has no tzinfo (it is read in ``timezone``).
        * ``business_weekdays`` is not empty and only contains 0–6.

    ``backend.arrival_estimator.validate_provider_arrival_config`` runs
    these checks and also checks ``supported_corridors``.

    Raises:
        ValueError: If any rule is broken. The message says which one.
    """
    checked = _require_calendar_object(provider)
    name = checked.provider_name.strip()
    if not name:
        raise ValueError("provider_name must not be empty.")
    load_timezone(checked.timezone, f"{name}: timezone")
    if checked.cutoff_time.tzinfo is not None:
        raise ValueError(
            f"{name}: cutoff_time must not have its own timezone; it is read "
            "in the provider's timezone."
        )
    _check_weekdays(checked, name)


def _check_day_rules(provider: ProviderArrivalConfig) -> None:
    """Quick check used by the date helpers: object type and weekdays only."""
    checked = _require_calendar_object(provider)
    _check_weekdays(checked, checked.provider_name.strip() or "provider")


def provider_zone(provider: ProviderArrivalConfig) -> ZoneInfo:
    """Return the provider's timezone as a ``ZoneInfo`` object.

    Raises:
        ValueError: If the timezone is not a known IANA timezone.
    """
    checked = _require_calendar_object(provider)
    name = checked.provider_name.strip() or "provider"
    return load_timezone(checked.timezone, f"{name}: timezone")


def non_business_day_reason(day: date, provider: ProviderArrivalConfig) -> str | None:
    """Return why ``day`` is not a business day, or ``None`` if it is one.

    Results: ``"holiday"`` or ``"non-business weekday"``.
    A holiday that also falls on a non-business weekday is reported as a
    holiday.

    Raises:
        ValueError: If the provider's business weekdays are unusable.
    """
    _check_day_rules(provider)
    if day in provider.holidays:
        return "holiday"
    if day.weekday() not in provider.business_weekdays:
        return "non-business weekday"
    return None


def is_business_day(day: date, provider: ProviderArrivalConfig) -> bool:
    """Return True if the provider processes and settles payments on ``day``.

    Raises:
        ValueError: If the provider's business weekdays are unusable.
    """
    return non_business_day_reason(day, provider) is None


def next_business_day(day: date, provider: ProviderArrivalConfig) -> date:
    """Return the first business day strictly **after** ``day``.

    The weekdays are checked first, so this always ends: there is at least
    one business weekday and the holiday list is finite.

    Raises:
        ValueError: If the provider's business weekdays are unusable, or the
            next business day would be after 9999-12-31.
    """
    _check_day_rules(provider)
    candidate = _day_after(day)
    while not is_business_day(candidate, provider):
        candidate = _day_after(candidate)
    return candidate


def processing_date_for(
    initiated_at: datetime, provider: ProviderArrivalConfig
) -> tuple[datetime, date]:
    """Apply the provider's cutoff rule to a timezone-aware initiation time.

    Steps:
        1. Convert ``initiated_at`` into the provider's timezone.
        2. If that local date is a business day **and** the local time is
           strictly before the cutoff, processing starts that day.
        3. Otherwise (at or after the cutoff, or a non-business day),
           processing starts on the next business day.

    Returns:
        ``(initiation time in the provider's timezone, processing date)``.

    Raises:
        ValueError: If ``initiated_at`` has no timezone, the provider's
            calendar is invalid (see ``validate_calendar``), or the dates
            involved fall outside 0001-01-01 to 9999-12-31.
    """
    validate_calendar(provider)
    if not isinstance(initiated_at, datetime):
        raise ValueError(
            "initiated_at must be a timezone-aware datetime, "
            f"got {type(initiated_at).__name__}."
        )
    if initiated_at.tzinfo is None or initiated_at.utcoffset() is None:
        raise ValueError("initiated_at must be timezone-aware.")
    try:
        local = initiated_at.astimezone(provider_zone(provider))
    except OverflowError:
        raise ValueError(
            f"initiated_at {initiated_at.isoformat()} is outside the supported "
            "date range in the provider's timezone."
        ) from None
    local_date = local.date()
    if is_business_day(local_date, provider) and local.time() < provider.cutoff_time:
        return local, local_date
    return local, next_business_day(local_date, provider)


def add_business_days(
    start: date, business_days: int, provider: ProviderArrivalConfig
) -> date:
    """Return the date ``business_days`` business days after ``start``.

    ``business_days = 0`` returns ``start`` unchanged. Weekends and
    holidays are skipped; calendar days are never simply added.

    Raises:
        ValueError: If ``business_days`` is not a whole number (int; ``True``
            and ``False`` are rejected), is negative, or the provider's
            business weekdays are unusable.
    """
    _check_day_rules(provider)
    if isinstance(business_days, bool) or not isinstance(business_days, int):
        raise ValueError(
            "business_days must be a whole number (int), "
            f"got {type(business_days).__name__}."
        )
    if business_days < 0:
        raise ValueError(
            f"business_days cannot be negative, got {business_days}."
        )
    current = start
    for _ in range(business_days):
        current = next_business_day(current, provider)
    return current


def business_days_between(
    start: date, end: date, provider: ProviderArrivalConfig
) -> int:
    """Count business days ``d`` with ``start < d <= end``.

    This is the inverse of ``add_business_days``: for a business day
    ``end``, ``add_business_days(start, business_days_between(start, end, p), p)``
    returns ``end``. The Data team can use it to turn a processing date
    and an arrival date into a settlement duration.

    Raises:
        ValueError: If ``end`` is before ``start``, or the provider's
            business weekdays are unusable.
    """
    _check_day_rules(provider)
    if end < start:
        raise ValueError(
            f"Invalid date range: end date {end.isoformat()} is before "
            f"start date {start.isoformat()}."
        )
    count = 0
    current = start
    while current < end:
        current += _ONE_DAY
        if is_business_day(current, provider):
            count += 1
    return count


def skipped_days(
    start: date, end: date, provider: ProviderArrivalConfig
) -> list[tuple[date, str]]:
    """List the non-business days ``d`` with ``start < d < end`` and why.

    Used to explain an estimate, for example
    ``[(date(2026, 1, 10), "non-business weekday"), ...]``.

    Raises:
        ValueError: If the provider's business weekdays are unusable.
    """
    _check_day_rules(provider)
    days: list[tuple[date, str]] = []
    if start >= end:  # nothing in between; also avoids stepping past 9999-12-31
        return days
    current = start + _ONE_DAY
    while current < end:
        reason = non_business_day_reason(current, provider)
        if reason is not None:
            days.append((current, reason))
        current += _ONE_DAY
    return days
