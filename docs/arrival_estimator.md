# Arrival Estimator – Backend A, Module 2

> **Prototype notice.** CrossBorder IQ is a hackathon prototype. It does **not**
> move real money. "Bank wire", "Provider A", "Provider B" and "Provider C" are
> **fictional**. Every calendar, holiday and settlement record in this document
> is a **synthetic example**, not real provider performance. An arrival estimate
> is a statistical estimate, **never a guarantee**.

Code: `backend/arrival_models.py`, `backend/arrival_calendar.py`,
`backend/arrival_history.py`, `backend/arrival_estimator.py`
Tests: `tests/test_arrival_estimator.py`

---

## 1. Purpose

The estimator answers: **"If I start this payment now through this provider,
when is the beneficiary likely to receive the money?"**

It does not simply add a fixed number of calendar days. Instead it:

1. applies the provider's **cutoff time** in the provider's **timezone**,
2. skips **weekends and configured holidays**,
3. looks at how long the provider's **past payments on the same corridor** took, and
4. returns an **earliest / expected / latest** arrival window, a **data-quality**
   rating and a plain-language **explanation**.

If there is no usable history, it says so (`INSUFFICIENT_DATA`) instead of
guessing.

Module 1 (`backend/cost_engine.py`) works out *how much* a payment costs.
Module 2 works out *when* it is likely to arrive. The two are separate and
neither imports the other.

## 2. Architecture

| File | Responsibility |
|---|---|
| `backend/arrival_models.py` | Read-only dataclasses and enums; type checks only |
| `backend/arrival_calendar.py` | Timezone conversion, cutoff rule, business days, holidays |
| `backend/arrival_history.py` | Reading raw records, validation, corridor matching, percentiles |
| `backend/arrival_estimator.py` | Public validation, `estimate_arrival`, `compare_arrivals`, explanations |

This follows Module 1's pattern: models check **types** when an object is
created; `validate_*` functions check **values** and raise `ValueError`
with a plain message. There are no third-party dependencies, no network
calls, no database, and the computer's clock and local timezone are never
used.

## 3. Data models (`backend/arrival_models.py`)

### `ProviderArrivalConfig`: one provider's calendar

| Field | Type | Meaning |
|---|---|---|
| `provider_name` | `str` | e.g. `"Provider A"` |
| `cutoff_time` | `datetime.time` (no tzinfo) | e.g. `time(15, 0)`; read in `timezone` |
| `timezone` | `str` | IANA name, e.g. `"Asia/Kolkata"` |
| `business_weekdays` | `frozenset[int]` | 0 = Monday … 6 = Sunday. Default `{0,1,2,3,4}` |
| `holidays` | `frozenset[date]` | Non-processing dates. Default: none |
| `supported_corridors` | `frozenset[str]` or `None` | e.g. `{"INR-USD"}`; `None` = no restriction |

The three collections are typed as `frozenset`. **In code checked with `mypy`,
pass `frozenset` values**, for example `holidays=frozenset({date(2026, 1, 26)})`.
Lists, tuples and sets are also accepted at run time and converted to
`frozenset`, but `mypy --strict` will report them as type errors.

### `SettlementObservation`: one historical payment

| Field | Type | Meaning |
|---|---|---|
| `provider_name` | `str` | Provider that handled it |
| `settlement_business_days` | `int` | Business days from processing date to arrival (see section 8) |
| `corridor` | `str` or `None` | e.g. `"INR-USD"` |
| `record_id` | `str` or `None` | Optional source identifier |

### `EstimationSettings`

| Field | Default | Meaning |
|---|---|---|
| `lower_percentile` | 10 | Percentile for the earliest arrival |
| `expected_percentile` | 50 | Percentile for the expected arrival |
| `upper_percentile` | 90 | Percentile for the latest arrival |
| `medium_quality_min_samples` | 10 | Fewest records for MEDIUM quality |
| `high_quality_min_samples` | 30 | Fewest records for HIGH quality |

### `ArrivalEstimate`: the result for one provider

`provider_name`, `status`, `initiated_at`, `initiated_at_provider_time`,
`processing_date`, `corridor`, `earliest_arrival`, `expected_arrival`,
`latest_arrival`, `sample_count`, `rejected_sample_count`,
`lower_settlement_business_days`, `median_settlement_business_days`,
`expected_settlement_business_days`, `upper_settlement_business_days`,
`lower_percentile`, `expected_percentile`, `upper_percentile`,
`percentile_method`, `data_quality`, `warnings`, `explanation`.

Arrival fields are `datetime.date` objects. With `INSUFFICIENT_DATA` every
arrival and duration field is `None`.

### Comparison and history models

* `ProviderArrivalResult`: `provider_name`, `input_index`, `status`,
  `estimate` (or `None`), `error` (or `None`).
* `ArrivalComparison`: `initiated_at`, `corridor`, `results` (ranked),
  `earliest_expected_provider`.
* `SettlementHistory`: `observations`, `rejected` (each a
  `RejectedRecord(index, reason, record_id)`), plus `usable_count` and
  `rejected_count`.
* `ArrivalStatus`: `"estimated"`, `"insufficient_data"`, `"error"`.
* `DataQuality`: `"high"`, `"medium"`, `"low"`, `"none"`.

## 4. Public functions

`backend/arrival_estimator.py`:

```python
estimate_arrival(
    initiated_at: datetime,
    provider: ProviderArrivalConfig,
    history: Sequence[SettlementObservation],
    corridor: str | None = None,
    settings: EstimationSettings = DEFAULT_SETTINGS,
    initiation_timezone: str | None = None,
) -> ArrivalEstimate

compare_arrivals(
    initiated_at: datetime,
    providers: Sequence[ProviderArrivalConfig],
    history: Sequence[SettlementObservation],
    corridor: str | None = None,
    settings: EstimationSettings = DEFAULT_SETTINGS,
    initiation_timezone: str | None = None,
) -> ArrivalComparison

validate_provider_arrival_config(provider: ProviderArrivalConfig) -> None
validate_estimation_settings(settings: EstimationSettings) -> None
resolve_initiation_time(initiated_at: datetime, initiation_timezone: str | None = None) -> datetime
```

`backend/arrival_history.py`:

```python
parse_settlement_records(records: Iterable[object],
                         providers: Sequence[ProviderArrivalConfig] = ()) -> SettlementHistory
nearest_rank_percentile(sorted_values: Sequence[int], percentile: int) -> int
validate_corridor(corridor: object) -> str
validate_observation(observation: SettlementObservation) -> None
select_durations(history, provider_name, corridor) -> ProviderDurations
```

`backend/arrival_calendar.py`:

```python
validate_calendar(provider: ProviderArrivalConfig) -> None
processing_date_for(initiated_at: datetime, provider) -> tuple[datetime, date]
is_business_day(day: date, provider) -> bool
next_business_day(day: date, provider) -> date
add_business_days(start: date, business_days: int, provider) -> date
business_days_between(start: date, end: date, provider) -> int
```

`validate_calendar` checks the name, timezone, cutoff time and business
weekdays; `validate_provider_arrival_config` runs it and also checks
`supported_corridors`. Every calendar helper checks the calendar it is
given: an unusable one (for example no business weekdays, or weekday `7`)
raises `ValueError` immediately instead of looping, and `processing_date_for`
also rejects an unknown timezone.

## 5. Input requirements

* **Initiation time**: a timezone-aware `datetime`, such as
  `datetime(2026, 1, 6, 11, 0, tzinfo=ZoneInfo("Asia/Kolkata"))`. A naive
  `datetime` (no tzinfo) is accepted **only** together with
  `initiation_timezone="Asia/Kolkata"` (see section 7).
* **Providers**: `ProviderArrivalConfig` objects with unique names.
* **History**: a list of `SettlementObservation` (it may be empty). Build it
  with `parse_settlement_records` from raw rows.
* **Corridor**: optional, two different three-letter uppercase currency codes,
  source first, e.g. `"INR-USD"`. For a Module 1 invoice this is
  `f"INR-{invoice.currency}"`.

### Raw historical record format (for the Data team)

No settlement dataset exists in `data/` yet. `parse_settlement_records`
expects one mapping per record, such as a row from `csv.DictReader`:

| Key | Required | Format |
|---|---|---|
| `provider_name` | yes | text, e.g. `Provider A` |
| `corridor` | no | `INR-USD` style; blank = no corridor |
| `record_id` | no | any text or whole number |
| `settlement_business_days` | one of these two | whole number ≥ 0, e.g. `2` or `"2"` |
| `processing_date` + `arrival_date` | | exactly `YYYY-MM-DD` (or `datetime.date`); converted with that provider's calendar |

Example CSV (synthetic):

```csv
record_id,provider_name,corridor,processing_date,arrival_date
S001,Provider A,INR-USD,2026-01-06,2026-01-08
S002,Provider A,INR-USD,2026-01-07,2026-01-07
```

```python
import csv
from backend.arrival_history import parse_settlement_records

with open("data/settlement_history.csv", newline="") as f:   # example path; no such file yet
    history = parse_settlement_records(csv.DictReader(f), providers)
print(history.usable_count, "usable,", history.rejected_count, "rejected")
for bad in history.rejected:
    print(bad.index, bad.record_id, bad.reason)
```

If the Data team's file uses different column names (for example
`provider` instead of `provider_name`, or timestamps instead of dates),
rename or convert the columns when building each dict. The engine does not
need changing. If they only have calendar-day durations, those **cannot**
be used directly: they need dates so business days can be counted.

## 6. Cutoff-time logic

1. Convert the initiation time into the provider's timezone.
2. If that **local date is a business day** and the **local time is strictly
   before** the cutoff, processing starts **that day**.
3. Otherwise (**at or after** the cutoff, or a weekend/holiday), processing
   starts on the **next business day**.

With a 15:00 cutoff: 14:59:59 → same day; **15:00:00 exactly → next business
day**; 15:01 → next business day; Saturday or Sunday → Monday (or the next
business day after any holidays). A cutoff of `00:00` means a payment is never
processed on the day it is started.

## 7. Timezone handling

* Uses the standard-library `zoneinfo` with IANA names such as `Asia/Kolkata`,
  `Europe/London` and `America/New_York`. **Windows users need
  `pip install tzdata`**, because Windows has no built-in IANA timezone database.
* Each provider uses its **own** timezone, so the same moment can be before one
  provider's cutoff and after another's. Example (tested): Mon 5 Jan 2026
  09:45 UTC is 15:15 in India (after a 15:00 cutoff, so it moves to Tuesday)
  but 09:45 in London (same day).
* Daylight saving is handled by converting the **actual moment**: 19:30 UTC is
  14:30 in New York on Fri 6 Mar 2026 (EST) but 15:30 on Mon 9 Mar 2026 (EDT).
* **Naive times + `initiation_timezone`**: a local time that does not exist
  (e.g. 02:30 on 8 Mar 2026 in New York, skipped when clocks go forward) or
  that happens twice (01:30 on 1 Nov 2026 in New York) is **rejected**. Pass a
  timezone-aware `datetime` for those moments.
* The computer's local timezone and clock are never used.

## 8. Business days, holidays and the settlement convention

A **business day** is a date whose weekday is in `business_weekdays` and which
is not in `holidays`. The calendar used is **the provider's own calendar**,
both for the cutoff rule and for counting settlement days.

**Settlement convention:** a duration of `n` business days means the money
arrives on the **`n`-th business day after the processing date**.

* `n = 0`: arrives on the processing date itself.
* `n = 1`: arrives on the next business day.
* Processing Friday, `n = 1`: Monday. `n = 2`: Tuesday.

Weekends and holidays are skipped one day at a time; calendar days are never
simply added. A holiday on a weekend changes nothing. No national holidays
are built in: every holiday must be configured. To block settlement on
destination-country holidays as well, add those dates to the provider's
`holidays`. (No destination-holiday data exists in the project yet.)

`business_days_between(start, end, provider)` counts business days `d` with
`start < d <= end`, which is the exact inverse of `add_business_days`.

## 9. Historical data analysis

For one provider and one corridor:

1. **Select** records whose provider name matches (ignoring case and
   surrounding spaces) **and** whose corridor matches **exactly**.
   `corridor=None` selects only records without a corridor. Corridors are
   never mixed, and another provider's records are **never** substituted.
2. **Exclude** invalid records (negative, above 250 business days, empty
   provider, bad corridor). They are never turned into 0. An invalid record
   is counted in `rejected_sample_count` (with a warning) **only if it can
   still be matched** to this provider and corridor, that is, its provider
   name matches and its corridor equals the requested one. A record whose
   provider name is empty or whose corridor is malformed cannot be matched to
   any provider and corridor, so it is excluded without being counted here.
   To see every bad record, use `parse_settlement_records`, which lists each
   rejected record with its position and reason.
3. Calculate the lower, median, expected and upper durations (section 10).
4. Count each duration forward from the processing date (section 8).

`parse_settlement_records` rejects, with a reason, records that have a
missing provider, a missing or blank duration, a non-whole or negative
duration, an invalid date (e.g. `2026-02-30`), a date not written exactly as
`YYYY-MM-DD` (e.g. `20260105`, `2026-1-5` or the week date `2026-W02-3`), an
arrival before processing, a processing date that is not a business day, a
duration that disagrees with the dates, or a provider with no calendar
supplied for date conversion.

Before reading any record, `parse_settlement_records` checks the provider
calendars it was given. An invalid calendar (see `validate_calendar`) or two
calendars with the same name (ignoring case and surrounding spaces) raises
`ValueError` for the whole call, because every date-based record would
otherwise be converted with the wrong calendar.

## 10. Percentile methodology

**Nearest-rank method.** Sort the `n` durations from smallest to largest. The
`P`-th percentile is the value at position **`ceil(P × n / 100)`**, counting
from 1. Only whole numbers are used, so the calculation is exact and
deterministic, and the result is always a duration that really occurred.

| Durations | P10 | P50 (median) | P90 |
|---|---|---|---|
| 1…10 | 1 | 5 | 9 |
| 1, 2, 3, 4 | 1 | **2** | 4 |
| 1…20 | 2 | 10 | 18 |

For an even number of values, the nearest-rank median is the **lower** of the
two middle values (2 for `1, 2, 3, 4`), not their average. The method name
`"nearest-rank"` is included in every estimate. `median_settlement_business_days`
is always the 50th percentile, even if `expected_percentile` is changed.

## 11. Data quality

| Usable records | `data_quality` | Meaning |
|---|---|---|
| 30 or more | `high` | Reasonable evidence |
| 10–29 | `medium` | Usable, but the window may shift as data grows |
| 1–9 | `low` | **Warning added**: low statistical confidence |
| 0 | `none` | `INSUFFICIENT_DATA`, no dates |

These thresholds are a **project convention**, not a statistical guarantee,
and can be changed in `EstimationSettings`. With one record, the earliest,
expected and latest dates are the same and an extra warning says the real
spread is unknown. Quality is based on sample size only; it does not check
whether the history is recent or representative.

## 12. Error handling

**Invalid inputs raise `ValueError`** with a plain message, for example:

| Problem | Message (start) |
|---|---|
| Naive datetime, no timezone | `initiated_at has no timezone.` |
| Unknown timezone | `Provider A: timezone 'Mars/Olympus' is not a known IANA timezone` |
| Cutoff with its own tzinfo | `cutoff_time must not have its own timezone` |
| Cutoff not a `time` | `cutoff_time must be a datetime.time such as time(15, 0)` |
| Weekday 7 | `business_weekdays must use 0 (Monday) to 6 (Sunday)` |
| No business weekdays | `business_weekdays must contain at least one day.` |
| Holiday as text | `holidays must contain datetime.date values` |
| Bad corridor | `corridor must be two different three-letter uppercase currency codes` |
| Corridor not offered | `Provider A: corridor 'INR-EUR' is not supported` |
| Percentiles out of order | `Percentiles must satisfy 1 <= lower <= expected <= upper <= 100` |
| Reversed date range | `Invalid date range: end date … is before start date …` |
| Empty provider list | `At least one provider configuration is required.` |
| Duplicate names | `Duplicate provider name: 'Provider A'` |
| Duplicate calendars passed to the parser | `Duplicate provider calendar name: 'Provider A'` |
| Invalid calendar passed to the parser | same messages as above, e.g. `Provider A: timezone …` |

**Valid inputs with no usable history do not raise.** They return
`status = INSUFFICIENT_DATA` with `None` dates and an explanation that lists
any corridors the provider does have records for.

**In `compare_arrivals`**, problems with the *shared* inputs (time, corridor
format, history, settings, empty or duplicate list) raise `ValueError`. A
problem with *one provider* (bad timezone, unsupported corridor, empty name)
becomes that provider's `ERROR` entry with the message, and the other
providers are still estimated. Only `ValueError` is caught; programming
errors are not hidden.

## 13. Limitations

* **No real data yet.** `data/` has no settlement history; all estimates in
  tests and docs use synthetic records.
* **Whole business days only.** Same-day timing (e.g. "arrives by 17:00") is
  not modelled.
* **One calendar per provider.** Destination-country holidays must be added
  to the provider's holiday list; there is no separate destination calendar.
* **Data quality looks only at sample size**, not at how recent or
  representative the records are, and not at seasonal patterns.
* **Nearest-rank percentiles** are coarse for small samples: with fewer than
  10 records, P10 is the minimum and P90 is near the maximum.
* **Corridor format** (`INR-USD`, currency-based) is a proposal that the Data
  team should confirm.
* **250 business-day sanity limit** on durations.
* An estimate can never be a guarantee: real payments can be delayed by
  compliance checks, intermediary banks or errors.

## 14. Example usage

```python
from datetime import date, datetime, time
from zoneinfo import ZoneInfo

from backend.arrival_estimator import compare_arrivals, estimate_arrival
from backend.arrival_models import ProviderArrivalConfig, SettlementObservation

provider_a = ProviderArrivalConfig(                     # synthetic config
    provider_name="Provider A",
    cutoff_time=time(15, 0),
    timezone="Asia/Kolkata",
    holidays=frozenset({date(2026, 1, 26)}),            # synthetic holiday
)
history = [                                             # synthetic records
    SettlementObservation("Provider A", days, "INR-USD")
    for days in (1, 1, 1, 2, 2, 2, 2, 2, 3, 3, 4, 5)
]

estimate = estimate_arrival(
    datetime(2026, 1, 6, 11, 0, tzinfo=ZoneInfo("Asia/Kolkata")),
    provider_a, history, corridor="INR-USD",
)
print(estimate.expected_arrival, estimate.data_quality, estimate.explanation)
```

### Worked examples

All three use the synthetic `provider_a` and `history` above: 12 records,
so P10 = 1, P50 = 2 and P90 = 4 business days, with **medium** quality.
Every date below was produced by the code and checked by hand.

**Example 1: weekday payment before cutoff.**
Initiated **Tue 06 Jan 2026 11:00 IST**, before 15:00 on a business day, so
processing starts **Tue 06 Jan**.

| | Duration | Date |
|---|---|---|
| Earliest (P10) | 1 | Wed 07 Jan 2026 |
| **Expected (P50)** | 2 | **Thu 08 Jan 2026** |
| Latest (P90) | 4 | Mon 12 Jan 2026 (skips Sat 10, Sun 11) |

**Example 2: payment after cutoff.**
Initiated **Tue 06 Jan 2026 15:30 IST**, after the cutoff, so processing
starts **Wed 07 Jan**.

| | Duration | Date |
|---|---|---|
| Earliest | 1 | Thu 08 Jan 2026 |
| **Expected** | 2 | **Fri 09 Jan 2026** |
| Latest | 4 | Tue 13 Jan 2026 (skips the weekend) |

Thirty minutes later, the whole window moves one business day, and the
latest date moves by four calendar days because of the weekend.

**Example 3: delayed by a weekend and a public holiday.**
Initiated **Fri 23 Jan 2026 16:00 IST**: after the cutoff. Sat 24 and Sun 25
are weekend days and Mon 26 Jan is a configured (synthetic) holiday, so
processing starts **Tue 27 Jan**.

| | Duration | Date |
|---|---|---|
| Earliest | 1 | Wed 28 Jan 2026 |
| **Expected** | 2 | **Thu 29 Jan 2026** |
| Latest | 4 | Mon 02 Feb 2026 (skips Sat 31 Jan, Sun 01 Feb) |

The explanation for example 3, exactly as produced:

> Initiated Fri 23 Jan 2026 16:00 IST (Asia/Kolkata, Provider A's timezone).
> That is at or after the 15:00 cutoff, so processing starts on the next
> business day, Tue 27 Jan 2026. Non-business days skipped: Sat 24 Jan 2026
> (non-business weekday); Sun 25 Jan 2026 (non-business weekday); Mon 26 Jan
> 2026 (holiday). Based on 12 historical records for Provider A on corridor
> INR-USD, settlement took 1 business day at the 10th percentile, 2 business
> days at the 50th and 4 business days at the 90th (nearest-rank method).
> Counting business days from the processing date gives an expected arrival
> of Thu 29 Jan 2026, within a window from Wed 28 Jan 2026 to Mon 02 Feb 2026.
> Non-business days skipped: Sat 31 Jan 2026 (non-business weekday); Sun 01
> Feb 2026 (non-business weekday). This is a statistical estimate from
> historical (synthetic) data, not a guaranteed arrival date.

## 15. Integration

### Backend C

```python
from backend.arrival_estimator import compare_arrivals
from backend.arrival_history import parse_settlement_records
from backend.arrival_models import ProviderArrivalConfig

from backend.arrival_estimator import validate_provider_arrival_config


def is_valid(provider: ProviderArrivalConfig) -> bool:
    try:
        validate_provider_arrival_config(provider)
    except ValueError:
        return False
    return True


# The parser rejects the whole call if any calendar is invalid, so give it
# only the valid ones. compare_arrivals still gets every provider and shows
# each invalid one as its own "error" entry.
valid_calendars = [p for p in providers if is_valid(p)]
history = parse_settlement_records(raw_rows, valid_calendars)    # once, at load
comparison = compare_arrivals(
    initiated_at,                     # timezone-aware datetime
    providers,                        # list[ProviderArrivalConfig]
    history.observations,
    corridor=f"INR-{invoice.currency}",
)
```

`parse_settlement_records` and `compare_arrivals` treat an invalid provider
differently on purpose. The parser stops, because a wrong calendar would
silently convert dates into wrong durations. The comparison continues,
because one provider's problem should not hide the others' estimates.

* Catch `ValueError` and return it as HTTP 400/422.
* Do not use `datetime.now()` without a timezone; use
  `datetime.now(ZoneInfo("Asia/Kolkata"))` or a UTC time.
* Report `history.rejected_count` in logs so bad data is visible.
* Module 2 does not import Module 1, and does not need FastAPI or a database.
  Backend C can show cost (Module 1) and arrival (Module 2) side by side by
  matching provider names. This task does not build a combined recommendation.

### Frontend (via Backend C's JSON)

```python
import json
from dataclasses import asdict

payload = json.dumps(asdict(comparison), default=lambda value: value.isoformat())
```

Dates become `"2026-01-08"`, and statuses become `"estimated"`,
`"insufficient_data"` or `"error"`. For each entry in `results`, show:

| Column | Field |
|---|---|
| Provider | `provider_name` |
| Expected arrival | `estimate.expected_arrival` |
| Arrival window | `estimate.earliest_arrival` – `estimate.latest_arrival` |
| Data quality | `estimate.data_quality` (+ `estimate.warnings`) |
| Why? | `estimate.explanation` |

For `insufficient_data` show "Not enough history"; for `error` show `error`.
Label the first entry "expected earliest", never "guaranteed fastest".

## Running the tests

```bash
python -m pytest tests/test_arrival_estimator.py -v
```
