"""Tests for the CrossBorder IQ arrival estimator (Backend A, Module 2).

Run from the repository root:

    python -m pytest tests/test_arrival_estimator.py -v

Every provider, calendar, holiday and settlement record below is a
SYNTHETIC test fixture. None of it describes real provider performance.
No test reads the current time or uses the network. Almost every test uses
in-memory data only. The exceptions are deliberate: the integration tests
read the Module 2 source files (to check their imports and that they never
read the clock) and start a separate Python process (to check that the
modules import on their own); one regression test reads
docs/arrival_estimator.md to check its usage example.

Calendar facts used (checked independently):
    2026-01-05 Mon, 2026-01-09 Fri, 2026-01-10 Sat, 2026-01-11 Sun,
    2026-01-12 Mon, 2026-01-23 Fri, 2026-01-26 Mon, 2026-10-02 Fri,
    2026-10-05 Mon. US clocks go forward on Sun 2026-03-08 and back on
    Sun 2026-11-01; UK clocks go forward on Sun 2026-03-29.
"""

from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
from dataclasses import asdict, replace
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from backend.arrival_calendar import (
    add_business_days,
    business_days_between,
    is_business_day,
    next_business_day,
    non_business_day_reason,
    processing_date_for,
    provider_zone,
    skipped_days,
    validate_calendar,
)
from backend.arrival_estimator import (
    compare_arrivals,
    estimate_arrival,
    resolve_initiation_time,
    validate_estimation_settings,
    validate_provider_arrival_config,
)
from backend.arrival_history import (
    nearest_rank_percentile,
    parse_settlement_records,
    select_durations,
    validate_corridor,
)
from backend.arrival_models import (
    ArrivalStatus,
    DataQuality,
    EstimationSettings,
    ProviderArrivalConfig,
    SettlementObservation,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
IST = ZoneInfo("Asia/Kolkata")
NEW_YORK = ZoneInfo("America/New_York")
LONDON = ZoneInfo("Europe/London")
UTC = timezone.utc

# Synthetic holidays used only by these tests.
HOLIDAY_MON_26_JAN = date(2026, 1, 26)
HOLIDAY_FRI_2_OCT = date(2026, 10, 2)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def ist(year: int, month: int, day: int, hour: int, minute: int = 0, **kw: Any) -> datetime:
    return datetime(year, month, day, hour, minute, tzinfo=IST, **kw)


def provider(
    name: str = "Provider A",
    cutoff: time = time(15, 0),
    tz: str = "Asia/Kolkata",
    **kw: Any,
) -> ProviderArrivalConfig:
    return ProviderArrivalConfig(name, cutoff, tz, **kw)


def history(name: str, *days: int, corridor: str | None = "INR-USD") -> list[SettlementObservation]:
    return [SettlementObservation(name, d, corridor) for d in days]


def processing(initiated: datetime, config: ProviderArrivalConfig) -> date:
    return processing_date_for(initiated, config)[1]


# ---------------------------------------------------------------------------
# Cutoff handling (tests 1–9)
# ---------------------------------------------------------------------------


class TestCutoff:
    def test_before_cutoff_same_day(self) -> None:
        assert processing(ist(2026, 1, 5, 10), provider()) == date(2026, 1, 5)

    def test_one_minute_and_one_microsecond_before_cutoff(self) -> None:
        assert processing(ist(2026, 1, 5, 14, 59), provider()) == date(2026, 1, 5)
        last_instant = datetime(2026, 1, 5, 14, 59, 59, 999999, tzinfo=IST)
        assert processing(last_instant, provider()) == date(2026, 1, 5)

    def test_exactly_at_cutoff_moves_to_next_day(self) -> None:
        assert processing(ist(2026, 1, 5, 15, 0), provider()) == date(2026, 1, 6)

    def test_after_cutoff_moves_to_next_day(self) -> None:
        assert processing(ist(2026, 1, 5, 15, 1), provider()) == date(2026, 1, 6)

    def test_after_cutoff_on_friday_moves_to_monday(self) -> None:
        assert processing(ist(2026, 1, 9, 15, 1), provider()) == date(2026, 1, 12)

    def test_saturday(self) -> None:
        assert processing(ist(2026, 1, 10, 10), provider()) == date(2026, 1, 12)

    def test_sunday(self) -> None:
        assert processing(ist(2026, 1, 11, 10), provider()) == date(2026, 1, 12)

    def test_before_cutoff_on_public_holiday(self) -> None:
        config = provider(holidays=[HOLIDAY_MON_26_JAN])
        assert processing(ist(2026, 1, 26, 9), config) == date(2026, 1, 27)

    def test_holiday_immediately_before_weekend(self) -> None:
        # Fri 2 Oct is a holiday, then Sat and Sun: processing Mon 5 Oct.
        config = provider(holidays=[HOLIDAY_FRI_2_OCT])
        assert processing(ist(2026, 10, 2, 9), config) == date(2026, 10, 5)

    def test_after_cutoff_before_long_weekend(self) -> None:
        # Fri 23 Jan after cutoff; Sat, Sun, then the Mon 26 Jan holiday.
        config = provider(holidays=[HOLIDAY_MON_26_JAN])
        assert processing(ist(2026, 1, 23, 16), config) == date(2026, 1, 27)

    def test_same_instant_different_provider_timezones(self) -> None:
        moment = datetime(2026, 1, 5, 9, 45, tzinfo=UTC)  # 15:15 IST, 09:45 London
        india = provider("India", tz="Asia/Kolkata")
        london = provider("London", tz="Europe/London")
        assert processing(moment, india) == date(2026, 1, 6)
        assert processing(moment, london) == date(2026, 1, 5)

    def test_provider_local_date_differs_from_initiator_date(self) -> None:
        # Tue 6 Jan 01:00 IST is still Mon 5 Jan 14:30 in New York.
        new_york = provider("NY", tz="America/New_York")
        local, start = processing_date_for(ist(2026, 1, 6, 1), new_york)
        assert local == datetime(2026, 1, 5, 14, 30, tzinfo=NEW_YORK)
        assert local.tzinfo == NEW_YORK
        assert start == date(2026, 1, 5)

    def test_us_daylight_saving_change(self) -> None:
        # 19:30 UTC is 14:30 EST before the change and 15:30 EDT after it.
        new_york = provider("NY", tz="America/New_York")
        before = datetime(2026, 3, 6, 19, 30, tzinfo=UTC)
        after = datetime(2026, 3, 9, 19, 30, tzinfo=UTC)
        assert processing(before, new_york) == date(2026, 3, 6)
        assert processing(after, new_york) == date(2026, 3, 10)

    def test_uk_daylight_saving_change(self) -> None:
        london = provider("UK", tz="Europe/London")
        assert processing(datetime(2026, 3, 27, 14, 30, tzinfo=UTC), london) == date(2026, 3, 27)
        assert processing(datetime(2026, 3, 30, 14, 30, tzinfo=UTC), london) == date(2026, 3, 31)

    def test_custom_cutoff_time(self) -> None:
        early = provider(cutoff=time(11, 30))
        assert processing(ist(2026, 1, 5, 11, 29), early) == date(2026, 1, 5)
        assert processing(ist(2026, 1, 5, 11, 30), early) == date(2026, 1, 6)

    def test_midnight_cutoff_never_same_day(self) -> None:
        midnight = provider(cutoff=time(0, 0))
        assert processing(ist(2026, 1, 5, 0, 0), midnight) == date(2026, 1, 6)

    def test_naive_datetime_rejected_by_calendar(self) -> None:
        with pytest.raises(ValueError, match="timezone-aware"):
            processing_date_for(datetime(2026, 1, 5, 10), provider())


class TestInitiationTime:
    def test_naive_without_timezone_rejected(self) -> None:
        with pytest.raises(ValueError, match="has no timezone"):
            resolve_initiation_time(datetime(2026, 1, 5, 10))

    def test_naive_with_explicit_timezone(self) -> None:
        resolved = resolve_initiation_time(datetime(2026, 1, 5, 10), "Asia/Kolkata")
        assert resolved == ist(2026, 1, 5, 10)

    def test_aware_with_extra_timezone_rejected(self) -> None:
        with pytest.raises(ValueError, match="already has a timezone"):
            resolve_initiation_time(ist(2026, 1, 5, 10), "Asia/Kolkata")

    def test_aware_returned_unchanged(self) -> None:
        moment = ist(2026, 1, 5, 10)
        assert resolve_initiation_time(moment) is moment

    def test_nonexistent_local_time_rejected(self) -> None:
        with pytest.raises(ValueError, match="does not exist"):
            resolve_initiation_time(datetime(2026, 3, 8, 2, 30), "America/New_York")

    def test_repeated_local_time_rejected(self) -> None:
        with pytest.raises(ValueError, match="happens twice"):
            resolve_initiation_time(datetime(2026, 11, 1, 1, 30), "America/New_York")

    def test_invalid_initiation_timezone(self) -> None:
        with pytest.raises(ValueError, match="not a known IANA timezone"):
            resolve_initiation_time(datetime(2026, 1, 5, 10), "Mars/Olympus")

    def test_date_instead_of_datetime(self) -> None:
        with pytest.raises(ValueError, match="not a date"):
            resolve_initiation_time(date(2026, 1, 5))  # type: ignore[arg-type]

    def test_estimate_rejects_naive_time(self) -> None:
        with pytest.raises(ValueError, match="has no timezone"):
            estimate_arrival(datetime(2026, 1, 5, 10), provider(), [])

    def test_estimate_accepts_naive_time_with_timezone(self) -> None:
        estimate = estimate_arrival(
            datetime(2026, 1, 5, 10), provider(), history("Provider A", 1),
            "INR-USD", initiation_timezone="Asia/Kolkata",
        )
        assert estimate.initiated_at == ist(2026, 1, 5, 10)
        assert estimate.processing_date == date(2026, 1, 5)


# ---------------------------------------------------------------------------
# Business-day calendar (tests 10–15)
# ---------------------------------------------------------------------------


class TestBusinessCalendar:
    def test_zero_days_is_same_day(self) -> None:
        assert add_business_days(date(2026, 1, 9), 0, provider()) == date(2026, 1, 9)

    def test_one_day_mid_week(self) -> None:
        assert add_business_days(date(2026, 1, 6), 1, provider()) == date(2026, 1, 7)

    def test_one_business_day_over_weekend(self) -> None:
        assert add_business_days(date(2026, 1, 9), 1, provider()) == date(2026, 1, 12)

    def test_multi_day_over_weekend(self) -> None:
        assert add_business_days(date(2026, 1, 9), 2, provider()) == date(2026, 1, 13)
        assert add_business_days(date(2026, 1, 8), 3, provider()) == date(2026, 1, 13)
        assert add_business_days(date(2026, 1, 5), 10, provider()) == date(2026, 1, 19)

    def test_over_public_holiday(self) -> None:
        config = provider(holidays=[HOLIDAY_MON_26_JAN])
        assert add_business_days(date(2026, 1, 23), 1, config) == date(2026, 1, 27)

    def test_consecutive_holidays(self) -> None:
        config = provider(holidays=[date(2026, 1, 12), date(2026, 1, 13)])
        assert add_business_days(date(2026, 1, 9), 1, config) == date(2026, 1, 14)
        assert processing(ist(2026, 1, 12, 9), config) == date(2026, 1, 14)

    def test_custom_business_weekdays(self) -> None:
        # Sunday-to-Thursday week (weekday numbers 6, 0, 1, 2, 3).
        config = provider(business_weekdays=[6, 0, 1, 2, 3])
        assert add_business_days(date(2026, 1, 8), 1, config) == date(2026, 1, 11)
        assert processing(ist(2026, 1, 9, 10), config) == date(2026, 1, 11)
        assert is_business_day(date(2026, 1, 11), config)
        assert not is_business_day(date(2026, 1, 9), config)

    def test_holiday_on_weekend_changes_nothing(self) -> None:
        config = provider(holidays=[date(2026, 1, 10)])
        assert add_business_days(date(2026, 1, 9), 1, config) == date(2026, 1, 12)

    def test_negative_days_rejected(self) -> None:
        with pytest.raises(ValueError, match="cannot be negative"):
            add_business_days(date(2026, 1, 9), -1, provider())

    def test_next_business_day_is_strictly_after(self) -> None:
        assert next_business_day(date(2026, 1, 5), provider()) == date(2026, 1, 6)

    def test_business_days_between(self) -> None:
        config = provider(holidays=[HOLIDAY_MON_26_JAN])
        assert business_days_between(date(2026, 1, 9), date(2026, 1, 13), config) == 2
        assert business_days_between(date(2026, 1, 9), date(2026, 1, 9), config) == 0
        assert business_days_between(date(2026, 1, 9), date(2026, 1, 11), config) == 0
        assert business_days_between(date(2026, 1, 23), date(2026, 1, 27), config) == 1

    def test_business_days_between_rejects_reversed_range(self) -> None:
        with pytest.raises(ValueError, match="Invalid date range"):
            business_days_between(date(2026, 1, 13), date(2026, 1, 9), provider())

    def test_between_is_inverse_of_add(self) -> None:
        config = provider(holidays=[HOLIDAY_MON_26_JAN, date(2026, 1, 27)])
        start = date(2026, 1, 19)
        for days in range(0, 15):
            end = add_business_days(start, days, config)
            assert business_days_between(start, end, config) == days


# ---------------------------------------------------------------------------
# Percentiles and historical analysis (tests 16–25)
# ---------------------------------------------------------------------------


class TestPercentiles:
    def test_median(self) -> None:
        assert nearest_rank_percentile(list(range(1, 11)), 50) == 5
        assert nearest_rank_percentile([1, 2, 3], 50) == 2
        # Even count: nearest-rank takes the lower of the two middle values.
        assert nearest_rank_percentile([1, 2, 3, 4], 50) == 2

    def test_lower_percentile(self) -> None:
        assert nearest_rank_percentile(list(range(1, 11)), 10) == 1
        assert nearest_rank_percentile(list(range(1, 21)), 10) == 2  # rank 2
        assert nearest_rank_percentile([4, 7, 9], 10) == 4  # rank ceil(0.3) = 1

    def test_upper_percentile(self) -> None:
        assert nearest_rank_percentile(list(range(1, 11)), 90) == 9
        assert nearest_rank_percentile(list(range(1, 21)), 90) == 18
        assert nearest_rank_percentile([1, 2, 3, 4], 90) == 4  # rank ceil(3.6) = 4
        assert nearest_rank_percentile([1, 2, 3, 4], 100) == 4

    @pytest.mark.parametrize("bad", [0, 101, -5, True, 50.0, "50"])
    def test_invalid_percentile(self, bad: Any) -> None:
        with pytest.raises(ValueError, match="from 1 to 100"):
            nearest_rank_percentile([1, 2, 3], bad)

    def test_no_values(self) -> None:
        with pytest.raises(ValueError, match="no values"):
            nearest_rank_percentile([], 50)


class TestHistoricalEstimate:
    def test_window_from_ten_observations(self) -> None:
        # Durations 0..9 (shuffled). P10 = 0, P50 = 4, P90 = 8 business days.
        records = history("Provider A", 5, 2, 9, 0, 7, 1, 8, 3, 6, 4)
        estimate = estimate_arrival(ist(2026, 1, 5, 10), provider(), records, "INR-USD")
        assert estimate.status is ArrivalStatus.ESTIMATED
        assert estimate.processing_date == date(2026, 1, 5)
        assert estimate.lower_settlement_business_days == 0
        assert estimate.median_settlement_business_days == 4
        assert estimate.expected_settlement_business_days == 4
        assert estimate.upper_settlement_business_days == 8
        assert estimate.earliest_arrival == date(2026, 1, 5)  # same day
        assert estimate.expected_arrival == date(2026, 1, 9)  # Mon + 4 = Fri
        assert estimate.latest_arrival == date(2026, 1, 15)  # Mon + 8 = next Thu
        assert estimate.sample_count == 10
        assert estimate.data_quality is DataQuality.MEDIUM
        assert estimate.percentile_method == "nearest-rank"
        assert (estimate.lower_percentile, estimate.expected_percentile,
                estimate.upper_percentile) == (10, 50, 90)

    def test_zero_day_settlement(self) -> None:
        estimate = estimate_arrival(
            ist(2026, 1, 5, 10), provider(), history("Provider A", 0, 0, 0), "INR-USD"
        )
        assert estimate.earliest_arrival == estimate.latest_arrival == date(2026, 1, 5)

    def test_single_observation(self) -> None:
        estimate = estimate_arrival(
            ist(2026, 1, 9, 10), provider(), history("Provider A", 1), "INR-USD"
        )
        assert estimate.earliest_arrival == estimate.expected_arrival == date(2026, 1, 12)
        assert estimate.latest_arrival == date(2026, 1, 12)
        assert estimate.sample_count == 1
        assert estimate.data_quality is DataQuality.LOW
        assert any("single record" in w.lower() for w in estimate.warnings)

    def test_small_sample_warning(self) -> None:
        estimate = estimate_arrival(
            ist(2026, 1, 5, 10), provider(), history("Provider A", 1, 2, 2, 3, 4), "INR-USD"
        )
        assert estimate.data_quality is DataQuality.LOW
        assert any("low statistical confidence" in w for w in estimate.warnings)

    def test_quality_thresholds(self) -> None:
        def quality(count: int) -> DataQuality:
            records = history("Provider A", *([2] * count))
            return estimate_arrival(ist(2026, 1, 5, 10), provider(), records, "INR-USD").data_quality

        assert quality(9) is DataQuality.LOW
        assert quality(10) is DataQuality.MEDIUM
        assert quality(29) is DataQuality.MEDIUM
        assert quality(30) is DataQuality.HIGH

    def test_no_low_confidence_warning_for_medium(self) -> None:
        estimate = estimate_arrival(
            ist(2026, 1, 5, 10), provider(), history("Provider A", *([2] * 10)), "INR-USD"
        )
        assert estimate.warnings == ()

    def test_no_observations(self) -> None:
        estimate = estimate_arrival(ist(2026, 1, 5, 10), provider(), [], "INR-USD")
        assert estimate.status is ArrivalStatus.INSUFFICIENT_DATA
        assert estimate.data_quality is DataQuality.NONE
        assert estimate.earliest_arrival is None
        assert estimate.expected_arrival is None
        assert estimate.latest_arrival is None
        assert estimate.median_settlement_business_days is None
        assert estimate.sample_count == 0
        assert estimate.processing_date == date(2026, 1, 5)  # still known
        assert "no arrival date is estimated" in estimate.explanation

    def test_invalid_observations_excluded_not_zeroed(self) -> None:
        records = history("Provider A", 3, 3, 3) + [
            SettlementObservation("Provider A", -1, "INR-USD"),
            SettlementObservation("Provider A", 9999, "INR-USD"),
        ]
        estimate = estimate_arrival(ist(2026, 1, 5, 10), provider(), records, "INR-USD")
        assert estimate.sample_count == 3
        assert estimate.rejected_sample_count == 2
        assert estimate.lower_settlement_business_days == 3  # not 0 and not -1
        assert any("2 matching historical records were excluded" in w for w in estimate.warnings)

    def test_only_invalid_observations_gives_insufficient(self) -> None:
        records = [SettlementObservation("Provider A", -2, "INR-USD")]
        estimate = estimate_arrival(ist(2026, 1, 5, 10), provider(), records, "INR-USD")
        assert estimate.status is ArrivalStatus.INSUFFICIENT_DATA
        assert estimate.rejected_sample_count == 1

    def test_mixed_providers_never_substituted(self) -> None:
        records = history("Provider A", 1, 1, 1) + history("Provider B", 20, 20, 20)
        a = estimate_arrival(ist(2026, 1, 5, 10), provider(), records, "INR-USD")
        assert a.sample_count == 3
        assert a.upper_settlement_business_days == 1
        c = estimate_arrival(ist(2026, 1, 5, 10), provider("Provider C"), records, "INR-USD")
        assert c.status is ArrivalStatus.INSUFFICIENT_DATA

    def test_provider_name_matching_ignores_case_and_spaces(self) -> None:
        records = history(" provider a ", 2, 2)
        estimate = estimate_arrival(ist(2026, 1, 5, 10), provider(), records, "INR-USD")
        assert estimate.sample_count == 2

    def test_corridors_kept_separate(self) -> None:
        records = history("Provider A", 1, 1, 1, corridor="INR-USD") + history(
            "Provider A", 5, 5, 5, corridor="INR-EUR"
        )
        usd = estimate_arrival(ist(2026, 1, 5, 10), provider(), records, "INR-USD")
        eur = estimate_arrival(ist(2026, 1, 5, 10), provider(), records, "INR-EUR")
        assert usd.expected_settlement_business_days == 1
        assert eur.expected_settlement_business_days == 5
        assert usd.sample_count == eur.sample_count == 3

    def test_unknown_corridor_lists_available_ones(self) -> None:
        records = history("Provider A", 1, corridor="INR-USD") + history(
            "Provider A", 5, corridor="INR-EUR"
        )
        gbp = estimate_arrival(ist(2026, 1, 5, 10), provider(), records, "INR-GBP")
        assert gbp.status is ArrivalStatus.INSUFFICIENT_DATA
        assert "INR-EUR, INR-USD" in gbp.explanation

    def test_no_corridor_does_not_mix_labelled_records(self) -> None:
        records = history("Provider A", 1, corridor="INR-USD") + history(
            "Provider A", 5, corridor="INR-EUR"
        )
        estimate = estimate_arrival(ist(2026, 1, 5, 10), provider(), records)
        assert estimate.status is ArrivalStatus.INSUFFICIENT_DATA

    def test_records_without_corridor(self) -> None:
        records = history("Provider A", 2, 2, corridor=None)
        estimate = estimate_arrival(ist(2026, 1, 5, 10), provider(), records)
        assert estimate.sample_count == 2
        assert "records without a corridor" in estimate.explanation

    def test_unsupported_corridor_rejected(self) -> None:
        config = provider(supported_corridors=["INR-USD"])
        with pytest.raises(ValueError, match="not supported"):
            estimate_arrival(ist(2026, 1, 5, 10), config, [], "INR-EUR")

    @pytest.mark.parametrize("bad", ["inr-usd", "INR_USD", "INRUSD", "INR-INR", "IN-US"])
    def test_invalid_corridor_format(self, bad: str) -> None:
        with pytest.raises(ValueError, match="corridor must be"):
            estimate_arrival(ist(2026, 1, 5, 10), provider(), [], bad)

    def test_deterministic_results(self) -> None:
        records = history("Provider A", 4, 1, 3, 2, 2, 5)
        first = estimate_arrival(ist(2026, 1, 5, 10), provider(), records, "INR-USD")
        again = estimate_arrival(ist(2026, 1, 5, 10), provider(), records, "INR-USD")
        reordered = estimate_arrival(
            ist(2026, 1, 5, 10), provider(), list(reversed(records)), "INR-USD"
        )
        assert first == again == reordered

    def test_custom_percentiles(self) -> None:
        settings = EstimationSettings(lower_percentile=25, expected_percentile=75, upper_percentile=100)
        records = history("Provider A", 1, 2, 3, 4)
        estimate = estimate_arrival(ist(2026, 1, 5, 10), provider(), records, "INR-USD", settings)
        assert estimate.lower_settlement_business_days == 1  # rank 1
        assert estimate.expected_settlement_business_days == 3  # rank 3
        assert estimate.median_settlement_business_days == 2  # always P50
        assert estimate.upper_settlement_business_days == 4

    def test_history_must_be_observations(self) -> None:
        with pytest.raises(ValueError, match="SettlementObservation"):
            estimate_arrival(ist(2026, 1, 5, 10), provider(), [{"provider_name": "A"}])  # type: ignore[list-item]
        with pytest.raises(ValueError, match="list of SettlementObservation"):
            estimate_arrival(ist(2026, 1, 5, 10), provider(), None)  # type: ignore[arg-type]

    def test_select_durations_reports_available_corridors(self) -> None:
        records = history("Provider A", 1, corridor="INR-USD") + history(
            "Provider A", 2, corridor=None
        )
        selected = select_durations(records, "Provider A", "INR-USD")
        assert selected.durations == (1,)
        assert selected.available_corridors == frozenset({"INR-USD", None})


class TestParseRecords:
    def test_valid_and_invalid_records(self) -> None:
        calendar = provider(holidays=[HOLIDAY_MON_26_JAN])
        raw: list[Any] = [
            {"provider_name": "Provider A", "settlement_business_days": 2, "corridor": "INR-USD"},
            {"provider_name": "Provider A", "settlement_business_days": "3", "record_id": "R2"},
            {"provider_name": "Provider A", "processing_date": "2026-01-23",
             "arrival_date": "2026-01-27", "corridor": "INR-USD"},
            {"settlement_business_days": 2},                                   # 3 no provider
            {"provider_name": "Provider A"},                                   # 4 no duration
            {"provider_name": "Provider A", "settlement_business_days": ""},   # 5 blank
            {"provider_name": "Provider A", "settlement_business_days": None}, # 6 None
            {"provider_name": "Provider A", "settlement_business_days": -1},   # 7 negative
            {"provider_name": "Provider A", "settlement_business_days": "2.5"},# 8 fraction
            {"provider_name": "Provider A", "settlement_business_days": "abc"},# 9 text
            {"provider_name": "Provider A", "settlement_business_days": True}, # 10 bool
            {"provider_name": "Provider A", "processing_date": "2026-02-30",
             "arrival_date": "2026-03-02"},                                    # 11 invalid date
            {"provider_name": "Provider A", "processing_date": "2026-01-09",
             "arrival_date": "2026-01-08"},                                    # 12 reversed
            {"provider_name": "Provider A", "processing_date": "2026-01-09"},  # 13 incomplete
            {"provider_name": "Provider A", "settlement_business_days": 1,
             "corridor": "usd"},                                               # 14 bad corridor
            {"provider_name": "Provider A", "settlement_business_days": 400},  # 15 too large
            "not a record",                                                    # 16
            {"provider_name": "Provider Z", "processing_date": "2026-01-09",
             "arrival_date": "2026-01-12"},                                    # 17 no calendar
            {"provider_name": "Provider A", "settlement_business_days": 5,
             "processing_date": "2026-01-09", "arrival_date": "2026-01-12"},   # 18 conflict
            {"provider_name": "Provider A", "processing_date": "2026-01-10",
             "arrival_date": "2026-01-12"},                                    # 19 Saturday start
        ]
        result = parse_settlement_records(raw, [calendar])
        assert result.usable_count == 3
        assert result.rejected_count == 17
        assert [r.index for r in result.rejected] == list(range(3, 20))
        assert [o.settlement_business_days for o in result.observations] == [2, 3, 1]
        assert result.observations[1].record_id == "R2"
        assert result.observations[1].corridor is None
        reasons = {r.index: r.reason for r in result.rejected}
        assert "provider_name is missing" in reasons[3]
        assert "settlement duration is missing" in reasons[4]
        assert "cannot be negative" in reasons[7]
        assert "whole number" in reasons[8]
        assert "YYYY-MM-DD" in reasons[11]
        assert "before processing_date" in reasons[12]
        assert "YYYY-MM-DD" in reasons[13]
        assert "corridor must be" in reasons[14]
        assert "sanity limit" in reasons[15]
        assert "mapping" in reasons[16]
        assert "no calendar" in reasons[17]
        assert "does not match" in reasons[18]
        assert "not a business day" in reasons[19]

    def test_empty_dataset(self) -> None:
        result = parse_settlement_records([])
        assert result.usable_count == 0
        assert result.rejected_count == 0

    @pytest.mark.parametrize("bad", [None, "records", {"provider_name": "A"}])
    def test_records_must_be_a_list(self, bad: Any) -> None:
        with pytest.raises(ValueError, match="list of record mappings"):
            parse_settlement_records(bad)

    def test_parsed_records_feed_estimator(self) -> None:
        raw = [{"provider_name": "Provider A", "settlement_business_days": str(d),
                "corridor": "INR-USD"} for d in (1, 2, 3)]
        parsed = parse_settlement_records(raw)
        estimate = estimate_arrival(
            ist(2026, 1, 5, 10), provider(), parsed.observations, "INR-USD"
        )
        assert estimate.expected_arrival == date(2026, 1, 7)


# ---------------------------------------------------------------------------
# Validation of configuration and settings
# ---------------------------------------------------------------------------


class TestValidation:
    def test_valid_provider_passes(self) -> None:
        validate_provider_arrival_config(
            provider(holidays=[HOLIDAY_MON_26_JAN], supported_corridors=["INR-USD"])
        )

    def test_empty_provider_name(self) -> None:
        with pytest.raises(ValueError, match="provider_name must not be empty"):
            validate_provider_arrival_config(provider("  "))

    @pytest.mark.parametrize("tz", ["Mars/Olympus", "", "IST+5"])
    def test_invalid_timezone(self, tz: str) -> None:
        with pytest.raises(ValueError, match="timezone"):
            validate_provider_arrival_config(provider(tz=tz))

    def test_cutoff_with_timezone_rejected(self) -> None:
        with pytest.raises(ValueError, match="cutoff_time must not have its own timezone"):
            validate_provider_arrival_config(provider(cutoff=time(15, 0, tzinfo=UTC)))

    @pytest.mark.parametrize("bad", ["15:00", 15, None])
    def test_cutoff_wrong_type(self, bad: Any) -> None:
        with pytest.raises(ValueError, match="cutoff_time must be a datetime.time"):
            ProviderArrivalConfig("Provider A", bad, "Asia/Kolkata")

    @pytest.mark.parametrize("days", [[], [0, 7], [-1], [0, 1, 2, 3, 4, 5, 6, 8]])
    def test_invalid_business_weekdays(self, days: list[int]) -> None:
        with pytest.raises(ValueError, match="business_weekdays"):
            validate_provider_arrival_config(provider(business_weekdays=days))

    @pytest.mark.parametrize("days", [["Mon"], [True], "01234", None])
    def test_business_weekdays_wrong_type(self, days: Any) -> None:
        with pytest.raises(ValueError, match="business_weekdays"):
            provider(business_weekdays=days)

    @pytest.mark.parametrize(
        "holidays", [["2026-01-26"], [datetime(2026, 1, 26)], "2026-01-26", None]
    )
    def test_invalid_holidays(self, holidays: Any) -> None:
        with pytest.raises(ValueError, match="holidays"):
            provider(holidays=holidays)

    def test_invalid_supported_corridors(self) -> None:
        with pytest.raises(ValueError, match="at least one corridor"):
            validate_provider_arrival_config(provider(supported_corridors=[]))
        with pytest.raises(ValueError, match="corridor must be"):
            validate_provider_arrival_config(provider(supported_corridors=["usd"]))

    def test_collections_stored_as_frozensets(self) -> None:
        config = provider(business_weekdays=[0, 1], holidays=[HOLIDAY_MON_26_JAN])
        assert config.business_weekdays == frozenset({0, 1})
        assert config.holidays == frozenset({HOLIDAY_MON_26_JAN})
        with pytest.raises(AttributeError):
            config.cutoff_time = time(9)  # type: ignore[misc]

    @pytest.mark.parametrize(
        "kwargs",
        [
            {"lower_percentile": 60},  # lower > expected
            {"upper_percentile": 40},  # upper < expected
            {"lower_percentile": 0},
            {"upper_percentile": 101},
        ],
    )
    def test_invalid_percentile_settings(self, kwargs: dict[str, int]) -> None:
        with pytest.raises(ValueError, match="Percentiles must satisfy"):
            validate_estimation_settings(EstimationSettings(**kwargs))

    def test_invalid_quality_thresholds(self) -> None:
        with pytest.raises(ValueError, match="Data-quality thresholds"):
            validate_estimation_settings(
                EstimationSettings(medium_quality_min_samples=40, high_quality_min_samples=30)
            )
        with pytest.raises(ValueError, match="Data-quality thresholds"):
            validate_estimation_settings(EstimationSettings(medium_quality_min_samples=0))

    def test_settings_reject_floats(self) -> None:
        with pytest.raises(ValueError, match="whole number"):
            EstimationSettings(lower_percentile=10.0)  # type: ignore[arg-type]

    def test_observation_types(self) -> None:
        with pytest.raises(ValueError, match="whole number"):
            SettlementObservation("Provider A", 1.5)  # type: ignore[arg-type]
        with pytest.raises(ValueError, match="provider_name"):
            SettlementObservation(None, 1)  # type: ignore[arg-type]

    def test_validate_corridor_returns_value(self) -> None:
        assert validate_corridor("INR-USD") == "INR-USD"


# ---------------------------------------------------------------------------
# Explanations
# ---------------------------------------------------------------------------


class TestExplanation:
    def test_before_cutoff_explanation(self) -> None:
        estimate = estimate_arrival(
            ist(2026, 1, 5, 10), provider(), history("Provider A", 1, 2, 3), "INR-USD"
        )
        text = estimate.explanation
        assert "before the 15:00 cutoff" in text
        assert "processing starts the same day, Mon 05 Jan 2026" in text
        assert "nearest-rank" in text
        assert "not a guaranteed arrival date" in text

    def test_holiday_and_weekend_explained(self) -> None:
        config = provider(holidays=[HOLIDAY_MON_26_JAN])
        estimate = estimate_arrival(
            ist(2026, 1, 23, 16), config, history("Provider A", 1), "INR-USD"
        )
        text = estimate.explanation
        assert "at or after the 15:00 cutoff" in text
        assert "Sat 24 Jan 2026 (non-business weekday)" in text
        assert "Mon 26 Jan 2026 (holiday)" in text
        assert estimate.processing_date == date(2026, 1, 27)
        assert estimate.expected_arrival == date(2026, 1, 28)

    def test_non_business_initiation_explained(self) -> None:
        estimate = estimate_arrival(
            ist(2026, 1, 10, 10), provider(), history("Provider A", 0), "INR-USD"
        )
        assert "Sat 10 Jan 2026 is not a business day" in estimate.explanation


# ---------------------------------------------------------------------------
# Comparison (tests 26–31)
# ---------------------------------------------------------------------------


@pytest.fixture
def four_providers() -> list[ProviderArrivalConfig]:
    return [
        provider("Bank Wire", cutoff=time(14, 0)),
        provider("Provider A"),
        provider("Provider B", tz="Europe/London"),
        provider("Provider C"),
    ]


@pytest.fixture
def four_histories() -> list[SettlementObservation]:
    return (
        history("Bank Wire", 3, 4, 5)
        + history("Provider A", 1, 1, 2)
        + history("Provider B", 0, 1, 1)
        + history("Provider C", 2, 2, 3)
    )


class TestComparison:
    def test_different_arrival_dates(
        self, four_providers: list[ProviderArrivalConfig],
        four_histories: list[SettlementObservation],
    ) -> None:
        # Mon 5 Jan 10:00 IST (04:30 London): everyone processes Mon 5 Jan.
        result = compare_arrivals(ist(2026, 1, 5, 10), four_providers, four_histories, "INR-USD")
        names = [r.provider_name for r in result.results]
        assert names == ["Provider B", "Provider A", "Provider C", "Bank Wire"]
        expected = {r.provider_name: r.estimate.expected_arrival for r in result.results
                    if r.estimate is not None}
        assert expected == {
            "Provider B": date(2026, 1, 6),
            "Provider A": date(2026, 1, 6),
            "Provider C": date(2026, 1, 7),
            "Bank Wire": date(2026, 1, 9),  # 3,4,5 → median 4 → Mon + 4
        }
        assert result.earliest_expected_provider == "Provider B"
        assert all(r.status is ArrivalStatus.ESTIMATED for r in result.results)

    def test_equal_expected_dates_use_latest_then_name(self) -> None:
        providers = [provider("Zeta"), provider("alpha"), provider("Beta")]
        records = (
            history("Zeta", 1, 1, 1)  # expected Tue, latest Tue
            + history("alpha", 1, 1, 3)  # expected Tue, latest Thu
            + history("Beta", 1, 1, 1)  # expected Tue, latest Tue
        )
        result = compare_arrivals(ist(2026, 1, 5, 10), providers, records, "INR-USD")
        assert [r.provider_name for r in result.results] == ["Beta", "Zeta", "alpha"]
        reversed_result = compare_arrivals(
            ist(2026, 1, 5, 10), list(reversed(providers)), records, "INR-USD"
        )
        assert [r.provider_name for r in reversed_result.results] == ["Beta", "Zeta", "alpha"]

    def test_provider_with_insufficient_history(
        self, four_providers: list[ProviderArrivalConfig],
        four_histories: list[SettlementObservation],
    ) -> None:
        records = [o for o in four_histories if o.provider_name != "Provider A"]
        result = compare_arrivals(ist(2026, 1, 5, 10), four_providers, records, "INR-USD")
        statuses = {r.provider_name: r.status for r in result.results}
        assert statuses["Provider A"] is ArrivalStatus.INSUFFICIENT_DATA
        assert result.results[-1].provider_name == "Provider A"
        assert sum(s is ArrivalStatus.ESTIMATED for s in statuses.values()) == 3

    def test_provider_with_invalid_configuration(
        self, four_providers: list[ProviderArrivalConfig],
        four_histories: list[SettlementObservation],
    ) -> None:
        four_providers[2] = replace(four_providers[2], timezone="Mars/Olympus")
        result = compare_arrivals(ist(2026, 1, 5, 10), four_providers, four_histories, "INR-USD")
        broken = result.results[-1]
        assert broken.provider_name == "Provider B"
        assert broken.status is ArrivalStatus.ERROR
        assert broken.estimate is None
        assert broken.error is not None and "Mars/Olympus" in broken.error
        assert result.earliest_expected_provider == "Provider A"
        assert sum(r.status is ArrivalStatus.ESTIMATED for r in result.results) == 3

    def test_unsupported_corridor_is_per_provider_error(
        self, four_providers: list[ProviderArrivalConfig],
        four_histories: list[SettlementObservation],
    ) -> None:
        four_providers[0] = replace(four_providers[0], supported_corridors=frozenset({"INR-EUR"}))
        result = compare_arrivals(ist(2026, 1, 5, 10), four_providers, four_histories, "INR-USD")
        by_name = {r.provider_name: r for r in result.results}
        assert by_name["Bank Wire"].status is ArrivalStatus.ERROR
        assert "not supported" in (by_name["Bank Wire"].error or "")

    def test_empty_provider_name_is_per_provider_error(
        self, four_histories: list[SettlementObservation]
    ) -> None:
        providers = [provider("Provider A"), provider("  ")]
        result = compare_arrivals(ist(2026, 1, 5, 10), providers, four_histories, "INR-USD")
        assert result.results[-1].status is ArrivalStatus.ERROR

    def test_empty_provider_list(self) -> None:
        with pytest.raises(ValueError, match="At least one provider"):
            compare_arrivals(ist(2026, 1, 5, 10), [], [])

    def test_duplicate_provider_names(self) -> None:
        with pytest.raises(ValueError, match="Duplicate provider name"):
            compare_arrivals(
                ist(2026, 1, 5, 10), [provider("Provider A"), provider(" provider a")], []
            )

    def test_non_list_providers(self) -> None:
        with pytest.raises(ValueError, match="list of ProviderArrivalConfig"):
            compare_arrivals(ist(2026, 1, 5, 10), None, [])  # type: ignore[arg-type]

    def test_shared_input_errors_fail_whole_call(
        self, four_providers: list[ProviderArrivalConfig]
    ) -> None:
        with pytest.raises(ValueError, match="has no timezone"):
            compare_arrivals(datetime(2026, 1, 5, 10), four_providers, [])
        with pytest.raises(ValueError, match="corridor must be"):
            compare_arrivals(ist(2026, 1, 5, 10), four_providers, [], "usd")

    def test_no_estimates_means_no_earliest_provider(
        self, four_providers: list[ProviderArrivalConfig]
    ) -> None:
        result = compare_arrivals(ist(2026, 1, 5, 10), four_providers, [], "INR-USD")
        assert result.earliest_expected_provider is None
        assert all(r.status is ArrivalStatus.INSUFFICIENT_DATA for r in result.results)
        assert [r.provider_name for r in result.results] == [
            "Bank Wire", "Provider A", "Provider B", "Provider C"
        ]

    def test_identity_preserved(
        self, four_providers: list[ProviderArrivalConfig],
        four_histories: list[SettlementObservation],
    ) -> None:
        result = compare_arrivals(ist(2026, 1, 5, 10), four_providers, four_histories, "INR-USD")
        for entry in result.results:
            assert four_providers[entry.input_index].provider_name == entry.provider_name
            if entry.estimate is not None:
                assert entry.estimate.provider_name == entry.provider_name

    def test_each_provider_uses_own_cutoff_and_timezone(
        self, four_providers: list[ProviderArrivalConfig],
        four_histories: list[SettlementObservation],
    ) -> None:
        # 14:30 IST = 09:00 London: after Bank Wire's 14:00 cutoff only.
        result = compare_arrivals(ist(2026, 1, 5, 14, 30), four_providers, four_histories, "INR-USD")
        processing_dates = {
            r.provider_name: r.estimate.processing_date
            for r in result.results if r.estimate is not None
        }
        assert processing_dates == {
            "Bank Wire": date(2026, 1, 6),
            "Provider A": date(2026, 1, 5),
            "Provider B": date(2026, 1, 5),
            "Provider C": date(2026, 1, 5),
        }

    def test_result_serialises_to_json(
        self, four_providers: list[ProviderArrivalConfig],
        four_histories: list[SettlementObservation],
    ) -> None:
        result = compare_arrivals(ist(2026, 1, 5, 10), four_providers, four_histories, "INR-USD")
        text = json.dumps(asdict(result), default=lambda value: value.isoformat())
        data = json.loads(text)
        first = data["results"][0]
        assert first["status"] == "estimated"
        assert first["estimate"]["expected_arrival"] == "2026-01-06"
        assert first["estimate"]["data_quality"] == "low"


# ---------------------------------------------------------------------------
# Integration (tests 32–35)
# ---------------------------------------------------------------------------


def _run_python(code: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-c", code], cwd=REPO_ROOT, capture_output=True, text=True,
        timeout=60, check=False,
    )


class TestIntegration:
    def test_module_1_imports_and_results_unchanged(self) -> None:
        from decimal import Decimal

        from backend.cost_engine import compare_routes
        from backend.cost_models import Invoice, ProviderConfig

        comparison = compare_routes(
            Invoice("INV001", Decimal("12000"), "USD"),
            [ProviderConfig("Bank Wire", Decimal("0.012"), Decimal("15"),
                            Decimal("0.001"), Decimal("25"), "USD")],
            Decimal("83"), Decimal("0.18"),
        )
        assert comparison.quotes[0].total_additional_cost_inr == Decimal("17044.88")

    def test_module_2_imports_without_module_1(self) -> None:
        result = _run_python(
            "import sys, backend.arrival_estimator; "
            "assert 'backend.cost_engine' not in sys.modules; print('ok')"
        )
        assert result.returncode == 0, result.stderr
        assert result.stdout.strip() == "ok"

    def test_module_2_needs_no_web_framework_database_or_network(self) -> None:
        """Module 2 files import only the standard library and backend.*."""
        allowed = set(sys.stdlib_module_names) | {"backend"}
        for name in ("arrival_models", "arrival_calendar", "arrival_history", "arrival_estimator"):
            source = (REPO_ROOT / "backend" / f"{name}.py").read_text(encoding="utf-8")
            for node in ast.walk(ast.parse(source)):
                modules: list[str] = []
                if isinstance(node, ast.Import):
                    modules = [alias.name for alias in node.names]
                elif isinstance(node, ast.ImportFrom) and node.module:
                    modules = [node.module]
                for module in modules:
                    assert module.split(".")[0] in allowed, f"{name} imports {module}"

    def test_module_2_does_not_read_the_clock(self) -> None:
        for name in ("arrival_calendar", "arrival_history", "arrival_estimator"):
            source = (REPO_ROOT / "backend" / f"{name}.py").read_text(encoding="utf-8")
            for forbidden in (".now(", ".today(", "utcnow(", "time.time("):
                assert forbidden not in source, f"{name} uses {forbidden}"

    def test_both_modules_together(self) -> None:
        result = _run_python(
            "from backend.cost_engine import compare_routes; "
            "from backend.arrival_estimator import compare_arrivals; print('ok')"
        )
        assert result.returncode == 0, result.stderr


def test_add_business_days_across_dst_change() -> None:
    """Business-day steps are unaffected by a DST change (dates have no clock time)."""
    new_york = provider("NY", tz="America/New_York")
    assert add_business_days(date(2026, 3, 6), 1, new_york) == date(2026, 3, 9)
    assert add_business_days(date(2026, 3, 6), 1, new_york) - date(2026, 3, 6) == timedelta(days=3)


# ---------------------------------------------------------------------------
# Regression tests for the issues found in the final review
# ---------------------------------------------------------------------------


def _python_blocks(markdown: str) -> list[str]:
    return [block.split("```", 1)[0] for block in markdown.split("```python\n")[1:]]


class TestReviewRegressions:
    # Issue 1: the documented usage example must run and pass mypy --strict.
    def _usage_example(self) -> str:
        doc = (REPO_ROOT / "docs" / "arrival_estimator.md").read_text(encoding="utf-8")
        examples = [b for b in _python_blocks(doc) if "provider_a = ProviderArrivalConfig(" in b]
        assert len(examples) == 1
        return examples[0]

    def test_doc_usage_example_runs(self) -> None:
        namespace: dict[str, Any] = {"print": lambda *args: None}  # keep test output quiet
        exec(compile(self._usage_example(), "doc", "exec"), namespace)
        assert namespace["estimate"].expected_arrival == date(2026, 1, 8)
        assert namespace["provider_a"].holidays == frozenset({HOLIDAY_MON_26_JAN})

    def test_doc_usage_example_passes_mypy_strict(self, tmp_path: Path) -> None:
        pytest.importorskip("mypy", reason="mypy is not installed")
        example = tmp_path / "doc_example.py"
        example.write_text(self._usage_example(), encoding="utf-8")
        result = subprocess.run(
            [sys.executable, "-m", "mypy", "--strict", "--cache-dir", str(tmp_path / "cache"),
             str(example)],
            cwd=REPO_ROOT, capture_output=True, text=True, timeout=300, check=False,
            env={**os.environ, "MYPYPATH": str(REPO_ROOT)},
        )
        assert result.returncode == 0, result.stdout + result.stderr

    # Issue 2: which invalid records are counted in rejected_sample_count.
    def test_rejected_count_only_includes_matchable_records(self) -> None:
        records = history("Provider A", 1, 2) + [
            SettlementObservation("Provider A", -1, "INR-USD"),  # counted
            SettlementObservation("Provider A", 2, "usd"),  # bad corridor: not matchable
            SettlementObservation("   ", 2, "INR-USD"),  # empty name: not matchable
            SettlementObservation("Provider A", -1, "INR-EUR"),  # other corridor
        ]
        estimate = estimate_arrival(ist(2026, 1, 5, 10), provider(), records, "INR-USD")
        assert estimate.sample_count == 2
        assert estimate.rejected_sample_count == 1

    # Issue 3: only YYYY-MM-DD text dates are accepted.
    @pytest.mark.parametrize("text", ["20260105", "2026-W02-1", "2026-1-5", "05-01-2026",
                                      "2026-01-05T00:00"])
    def test_parser_rejects_other_date_formats(self, text: str) -> None:
        raw = [{"provider_name": "Provider A", "processing_date": text,
                "arrival_date": "2026-01-07"}]
        result = parse_settlement_records(raw, [provider()])
        assert result.usable_count == 0
        assert "YYYY-MM-DD" in result.rejected[0].reason

    def test_parser_accepts_documented_formats(self) -> None:
        raw = [
            {"provider_name": "Provider A", "processing_date": "2026-01-05",
             "arrival_date": " 2026-01-07 "},
            {"provider_name": "Provider A", "processing_date": date(2026, 1, 5),
             "arrival_date": date(2026, 1, 7)},
        ]
        result = parse_settlement_records(raw, [provider()])
        assert [o.settlement_business_days for o in result.observations] == [2, 2]

    # Issue 4: calendars are validated before any record is read.
    @pytest.mark.parametrize(
        "calendar, message",
        [
            (provider(tz="Mars/Olympus"), "not a known IANA timezone"),
            (provider(business_weekdays=[]), "at least one day"),
            (provider(business_weekdays=[0, 9]), "0 \\(Monday\\) to 6 \\(Sunday\\)"),
            (provider("  "), "provider_name must not be empty"),
            (provider(cutoff=time(15, 0, tzinfo=UTC)), "cutoff_time must not have"),
        ],
    )
    def test_parser_rejects_invalid_calendar(
        self, calendar: ProviderArrivalConfig, message: str
    ) -> None:
        raw = [{"provider_name": "Provider A", "settlement_business_days": 1}]
        with pytest.raises(ValueError, match=message):
            parse_settlement_records(raw, [calendar])

    def test_parser_rejects_non_calendar_providers(self) -> None:
        with pytest.raises(ValueError, match="ProviderArrivalConfig object"):
            parse_settlement_records([], [{"provider_name": "Provider A"}])  # type: ignore[list-item]
        with pytest.raises(ValueError, match="list of ProviderArrivalConfig"):
            parse_settlement_records([], None)  # type: ignore[arg-type]

    # Issue 5: duplicate calendar names are an error, not "last one wins".
    def test_parser_rejects_duplicate_calendars(self) -> None:
        twin = provider(" provider a ", holidays=[date(2026, 1, 6)])
        with pytest.raises(ValueError, match="Duplicate provider calendar name"):
            parse_settlement_records([], [provider(), twin])

    # Issue 6: helpers fail fast with ValueError on an unusable calendar.
    @pytest.mark.parametrize("weekdays", [[], [9], [0, -1]])
    def test_calendar_helpers_reject_unusable_weekdays(self, weekdays: list[int]) -> None:
        bad = provider(business_weekdays=weekdays)
        start, end = date(2026, 1, 5), date(2026, 1, 9)
        calls = [
            lambda: next_business_day(start, bad),
            lambda: add_business_days(start, 1, bad),
            lambda: add_business_days(start, 0, bad),
            lambda: business_days_between(start, end, bad),
            lambda: is_business_day(start, bad),
            lambda: non_business_day_reason(start, bad),
            lambda: skipped_days(start, end, bad),
            lambda: processing_date_for(ist(2026, 1, 5, 10), bad),
            lambda: validate_calendar(bad),
        ]
        for call in calls:
            with pytest.raises(ValueError, match="business_weekdays"):
                call()

    def test_calendar_helpers_reject_unknown_timezone(self) -> None:
        bad = provider(tz="Mars/Olympus")
        with pytest.raises(ValueError, match="not a known IANA timezone"):
            processing_date_for(ist(2026, 1, 5, 10), bad)
        with pytest.raises(ValueError, match="not a known IANA timezone"):
            provider_zone(bad)

    def test_calendar_helpers_reject_non_calendar(self) -> None:
        with pytest.raises(ValueError, match="ProviderArrivalConfig object"):
            add_business_days(date(2026, 1, 5), 1, "Provider A")  # type: ignore[arg-type]

    def test_validate_calendar_accepts_valid_calendar(self) -> None:
        validate_calendar(provider(business_weekdays=[6, 0, 1, 2, 3]))

    # Issue 9: initiated_at for a naive time plus initiation_timezone.
    def test_initiated_at_with_supplied_timezone(self) -> None:
        estimate = estimate_arrival(
            datetime(2026, 1, 5, 10), provider("NY", tz="America/New_York"),
            history("NY", 1), "INR-USD", initiation_timezone="Asia/Kolkata",
        )
        assert estimate.initiated_at == ist(2026, 1, 5, 10)
        assert estimate.initiated_at.tzinfo == IST
        assert estimate.initiated_at_provider_time.tzinfo == NEW_YORK

    # Issue 10: records with both a duration and dates still behave the same.
    def test_bad_duration_with_valid_dates_is_rejected(self) -> None:
        raw = [{"provider_name": "Provider A", "settlement_business_days": "two",
                "processing_date": "2026-01-05", "arrival_date": "2026-01-07"}]
        result = parse_settlement_records(raw, [provider()])
        assert "whole number" in result.rejected[0].reason

    def test_matching_duration_and_dates_is_accepted(self) -> None:
        raw = [{"provider_name": "Provider A", "settlement_business_days": "2",
                "processing_date": "2026-01-05", "arrival_date": "2026-01-07"}]
        result = parse_settlement_records(raw, [provider()])
        assert result.observations[0].settlement_business_days == 2

    # Issue 11: the excluded-records warning reads the same in both paths.
    def test_excluded_warning_identical_in_both_paths(self) -> None:
        one_bad = [SettlementObservation("Provider A", -1, "INR-USD")]
        insufficient = estimate_arrival(ist(2026, 1, 5, 10), provider(), one_bad, "INR-USD")
        estimated = estimate_arrival(
            ist(2026, 1, 5, 10), provider(), history("Provider A", *([2] * 10)) + one_bad,
            "INR-USD",
        )
        singular = "1 matching historical record was excluded as invalid."
        assert singular in insufficient.warnings
        assert singular in estimated.warnings


# ---------------------------------------------------------------------------
# Regression tests for the final cleanup
# ---------------------------------------------------------------------------


class TestFinalCleanup:
    # Fix 1: clear ValueError for wrong input types.
    @pytest.mark.parametrize("bad_zone", [ZoneInfo("Asia/Kolkata"), 5, b"Asia/Kolkata"])
    def test_initiation_timezone_must_be_text(self, bad_zone: Any) -> None:
        with pytest.raises(ValueError, match="initiation_timezone must be text"):
            resolve_initiation_time(datetime(2026, 1, 5, 10), bad_zone)
        with pytest.raises(ValueError, match="initiation_timezone must be text"):
            estimate_arrival(datetime(2026, 1, 5, 10), provider(), [],
                             initiation_timezone=bad_zone)
        with pytest.raises(ValueError, match="initiation_timezone must be text"):
            compare_arrivals(datetime(2026, 1, 5, 10), [provider()], [],
                             initiation_timezone=bad_zone)

    @pytest.mark.parametrize("value", [date(2026, 1, 5), "2026-01-05T10:00", None])
    def test_processing_date_for_rejects_non_datetime(self, value: Any) -> None:
        with pytest.raises(ValueError, match="must be a timezone-aware datetime"):
            processing_date_for(value, provider())

    @pytest.mark.parametrize("days", [True, False, 2.0, "2", None])
    def test_add_business_days_rejects_non_int(self, days: Any) -> None:
        with pytest.raises(ValueError, match="business_days must be a whole number"):
            add_business_days(date(2026, 1, 5), days, provider())

    def test_valid_inputs_unchanged(self) -> None:
        assert add_business_days(date(2026, 1, 9), 1, provider()) == date(2026, 1, 12)
        assert resolve_initiation_time(datetime(2026, 1, 5, 10), "Asia/Kolkata") == ist(2026, 1, 5, 10)

    # Fix 2: unsorted input gives the documented nearest-rank result.
    def test_percentile_of_unsorted_input(self) -> None:
        values = [5, 1, 3]
        assert nearest_rank_percentile(values, 10) == 1
        assert nearest_rank_percentile(values, 50) == 3
        assert nearest_rank_percentile(values, 100) == 5
        assert values == [5, 1, 3]  # caller's list is not changed

    def test_percentile_same_for_any_order(self) -> None:
        ordered = list(range(1, 21))
        shuffled = [7, 20, 1, 14, 3, 18, 9, 12, 5, 16, 2, 19, 8, 11, 4, 17, 10, 13, 6, 15]
        for p in (1, 10, 25, 50, 75, 90, 100):
            assert nearest_rank_percentile(shuffled, p) == nearest_rank_percentile(ordered, p)

    def test_percentile_keyword_argument_still_works(self) -> None:
        assert nearest_rank_percentile(sorted_values=(4, 2), percentile=50) == 2


# ---------------------------------------------------------------------------
# Regression tests: dates at the edge of the supported range (PR #2 review)
# ---------------------------------------------------------------------------


class TestDateRangeLimits:
    """Dates past 9999-12-31 give a clear ValueError, never OverflowError."""

    def test_calendar_helpers_raise_value_error(self) -> None:
        with pytest.raises(ValueError, match="after 9999-12-31 are not supported"):
            next_business_day(date(9999, 12, 31), provider())
        with pytest.raises(ValueError, match="after 9999-12-31 are not supported"):
            add_business_days(date(9999, 12, 30), 5, provider())
        assert skipped_days(date.max, date.max, provider()) == []

    def test_estimate_past_last_date_raises_value_error(self) -> None:
        with pytest.raises(ValueError, match="9999-12-31"):
            estimate_arrival(
                datetime(9999, 12, 31, 23, 0, tzinfo=timezone.utc),
                provider(), history("Provider A", 1, 2, 3), "INR-USD",
            )

    def test_conversion_outside_range_raises_value_error(self) -> None:
        new_york = provider(tz="America/New_York")
        with pytest.raises(ValueError, match="outside the supported date range"):
            # India is ahead of UTC, so the last UTC moment is past 9999-12-31 there.
            processing_date_for(datetime.max.replace(tzinfo=timezone.utc), provider())
        with pytest.raises(ValueError, match="outside the supported date range"):
            resolve_initiation_time(datetime(9999, 12, 31, 23, 0), "America/New_York")

    def test_one_provider_out_of_range_does_not_stop_others(self) -> None:
        # Provider B settles only on Mondays and needs 250 business days, which
        # goes past 9999-12-31; Provider A still gets its estimate.
        mondays_only = provider("Provider B", business_weekdays=frozenset({0}))
        result = compare_arrivals(
            datetime(9999, 6, 1, 4, 0, tzinfo=timezone.utc),
            [provider(), mondays_only],
            history("Provider A", 1, 2, 3) + history("Provider B", 250),
            "INR-USD",
        )
        status = {r.provider_name: r.status for r in result.results}
        assert status == {"Provider A": ArrivalStatus.ESTIMATED, "Provider B": ArrivalStatus.ERROR}
        error = next(r.error for r in result.results if r.provider_name == "Provider B")
        assert error is not None and "9999-12-31" in error

    def test_year_one_still_works(self) -> None:
        estimate = estimate_arrival(
            datetime(1, 1, 1, 12, 0, tzinfo=timezone.utc), provider(),
            history("Provider A", 1, 2, 3), "INR-USD",
        )
        assert estimate.expected_arrival is not None
