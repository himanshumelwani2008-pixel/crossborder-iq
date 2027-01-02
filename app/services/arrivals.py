"""Arrival estimates for ``GET /arrival-estimates`` (Backend A).

The estimates come only from Backend A's Arrival Estimator library
(``backend/arrival_estimator.py``) applied to recorded synthetic settlement
history. This layer only reads the inputs:

* Providers and their cut-off times (``cutoff_ist``) come from the canonical
  ``providers.json``. Cut-offs are India time (``Asia/Kolkata``).
* History comes from the synthetic demo payments file
  (``07_synthetic_demo_data/payments.csv``, or ``CBIQ_ARRIVAL_HISTORY_FILE``):
  credited payments, with processing date, credited date and business days.
  Each row's corridor is ``INR-<currency>``. Rows that are not credited are
  left out; rows whose dates and day count disagree are rejected by the
  library and counted.
* Calendars are Monday to Friday. **No holidays are configured**: the project
  has no Indian or provider holiday data, and the synthetic history matches a
  weekday-only calendar. Every response says so.

When a provider has no history for the corridor, the library returns
``INSUFFICIENT_DATA`` with no dates. Nothing is estimated from the provider's
advertised ``settle_min_days`` / ``settle_max_days``.
"""

from __future__ import annotations

import csv
import json
import logging
import os
import re
from datetime import datetime, time, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any

from backend.arrival_estimator import compare_arrivals
from backend.arrival_history import parse_settlement_records
from backend.arrival_models import ArrivalComparison, ProviderArrivalConfig, SettlementObservation
from backend.provider_configs import DEFAULT_PROVIDERS_PATH, SUPPORTED_CURRENCIES

logger = logging.getLogger(__name__)

HISTORY_ENV_VAR = "CBIQ_ARRIVAL_HISTORY_FILE"
DEFAULT_HISTORY_PATH = (Path(__file__).resolve().parents[2] / "crossborder-iq-data"
                        / "07_synthetic_demo_data" / "payments.csv")
PROVIDER_TIMEZONE = "Asia/Kolkata"
HISTORY_SOURCE = "synthetic demo payments (07_synthetic_demo_data/payments.csv)"
CALENDAR_NOTE = ("Business days are Monday to Friday. No holidays are configured: the "
                 "project has no holiday data for these providers.")

_CUTOFF = re.compile(r"([01][0-9]|2[0-3]):([0-5][0-9])")
_HISTORY_COLUMNS = ("payment_id", "provider_id", "currency", "status",
                    "processing_start_date", "credited_date", "business_days_to_arrive")


class ArrivalError(Exception):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


def _unavailable(what: str, problem: Exception) -> ArrivalError:
    logger.warning("Arrival %s unavailable: %s", what, problem)  # may hold server paths
    return ArrivalError(503, "ARRIVAL_DATA_UNAVAILABLE", f"Arrival {what} is not available")


def _provider_calendars(path: Path) -> tuple[tuple[str, ProviderArrivalConfig], ...]:
    """``(provider_id, calendar)`` in file order, from providers.json."""
    data = json.loads(path.read_text(encoding="utf-8"))
    providers = data["providers"]
    if not isinstance(providers, list) or not providers:
        raise ValueError("providers.json has no providers")
    result = []
    for entry in providers:
        provider_id, name, cutoff = entry["provider_id"], entry["name"], entry["cutoff_ist"]
        if not all(isinstance(v, str) and v.strip() for v in (provider_id, name, cutoff)):
            raise ValueError("provider_id, name and cutoff_ist must be text")
        match = _CUTOFF.fullmatch(cutoff)
        if match is None:
            raise ValueError(f"cutoff_ist {cutoff!r} is not HH:MM")
        result.append((provider_id, ProviderArrivalConfig(
            provider_name=name, cutoff_time=time(int(match[1]), int(match[2])),
            timezone=PROVIDER_TIMEZONE)))
    if len({pid for pid, _ in result}) != len(result):
        raise ValueError("duplicate provider_id in providers.json")
    return tuple(result)


def _history_path() -> Path:
    raw = os.getenv(HISTORY_ENV_VAR)
    return Path(raw) if raw else DEFAULT_HISTORY_PATH


@lru_cache(maxsize=4)
def _load(providers_path: Path, history_path: Path, history_mtime: float
          ) -> tuple[tuple[tuple[str, ProviderArrivalConfig], ...],
                     tuple[SettlementObservation, ...], int, int]:
    calendars = _provider_calendars(providers_path)
    names = {pid: cfg.provider_name for pid, cfg in calendars}
    with history_path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        missing = [c for c in _HISTORY_COLUMNS if c not in (reader.fieldnames or [])]
        if missing:
            raise ValueError("history file lacks columns: " + ", ".join(missing))
        rows = list(reader)
    credited = [r for r in rows if r["status"] == "credited"]
    records = [{
        "record_id": r["payment_id"],
        # An unknown provider keeps its id as name and so matches no calendar.
        "provider_name": names.get(r["provider_id"], r["provider_id"]),
        "corridor": "INR-" + r["currency"],
        "processing_date": r["processing_start_date"],
        "arrival_date": r["credited_date"],
        "settlement_business_days": r["business_days_to_arrive"],
    } for r in credited]
    history = parse_settlement_records(records, [cfg for _, cfg in calendars])
    return calendars, history.observations, len(history.rejected), len(rows) - len(credited)


def _inputs() -> tuple[tuple[tuple[str, ProviderArrivalConfig], ...],
                       tuple[SettlementObservation, ...], int, int]:
    try:
        calendars = _provider_calendars(DEFAULT_PROVIDERS_PATH)  # fail early, uncached
        del calendars
    except (OSError, ValueError, KeyError, TypeError) as problem:
        raise _unavailable("provider configuration", problem) from problem
    path = _history_path()
    try:
        return _load(DEFAULT_PROVIDERS_PATH, path, path.stat().st_mtime)
    except (OSError, ValueError, KeyError, UnicodeDecodeError, csv.Error) as problem:
        raise _unavailable("history", problem) from problem


def _initiated_at(text: str | None) -> datetime:
    if text is None:
        return datetime.now(timezone.utc).replace(microsecond=0)
    try:
        value = datetime.fromisoformat(text)
    except ValueError as problem:
        raise ArrivalError(422, "INVALID_REQUEST", "Invalid request: initiated_at") from problem
    if value.tzinfo is None or value.utcoffset() is None:
        raise ArrivalError(422, "INVALID_REQUEST",
                           "initiated_at must include a UTC offset, such as +05:30")
    return value


def _day(value: Any) -> str | None:
    return None if value is None else value.isoformat()


def estimate(currency: str, initiated_at: str | None) -> dict[str, Any]:
    """Compare arrival for every provider for an ``INR-<currency>`` payment."""
    if currency not in SUPPORTED_CURRENCIES:
        raise ArrivalError(422, "UNSUPPORTED_CURRENCY", f"Unsupported currency {currency!r}.")
    start = _initiated_at(initiated_at)
    calendars, history, rejected, not_credited = _inputs()
    corridor = "INR-" + currency
    try:
        comparison: ArrivalComparison = compare_arrivals(
            start, [cfg for _, cfg in calendars], history, corridor)
    except ValueError as problem:  # e.g. a date outside the supported range
        raise ArrivalError(422, "INVALID_REQUEST", str(problem)) from problem
    ids = {cfg.provider_name: pid for pid, cfg in calendars}
    results = []
    for result in comparison.results:
        e = result.estimate
        results.append({
            "provider_id": ids[result.provider_name],
            "provider_name": result.provider_name,
            "status": result.status.value,
            "processing_date": _day(e.processing_date) if e else None,
            "earliest_arrival": _day(e.earliest_arrival) if e else None,
            "expected_arrival": _day(e.expected_arrival) if e else None,
            "latest_arrival": _day(e.latest_arrival) if e else None,
            "sample_count": e.sample_count if e else 0,
            "data_quality": e.data_quality.value if e else None,
            "percentiles": ({"lower": e.lower_percentile, "expected": e.expected_percentile,
                             "upper": e.upper_percentile, "method": e.percentile_method}
                            if e else None),
            "warnings": list(e.warnings) if e else [],
            "explanation": e.explanation if e else (result.error or ""),
            "error": result.error,
        })
    first = comparison.earliest_expected_provider
    return {
        "currency": currency,
        "corridor": corridor,
        "initiated_at": start.isoformat(),
        "provider_timezone": PROVIDER_TIMEZONE,
        "results": results,
        "earliest_expected_provider_id": ids.get(first) if first else None,
        "history_source": HISTORY_SOURCE,
        "history_rows_rejected": rejected,
        "history_rows_not_credited": not_credited,
        "calendar_note": CALENDAR_NOTE,
        "guaranteed": False,
    }
