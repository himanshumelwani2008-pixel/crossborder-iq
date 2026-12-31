"""Read and check the Data team's canonical FX snapshot (Backend A).

Canonical file: ``crossborder-iq-data/12_live_data/fx_latest.json`` (ECB
reference rates via Frankfurter). The Data team's rules, enforced here:

* base ``INR`` and the convention "INR per 1 unit of foreign currency";
* stale when the source observation date ``as_of`` is more than 72 hours
  old. ``as_of`` is a date, so its age is counted from 00:00 UTC that day;
* cached or fallback rates are never used;
* every rate used has the same ``as_of`` as the snapshot;
* AED has no approved source, so an AED entry is ignored.

Nothing here fetches a rate.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Optional, Union

__all__ = [
    "DEFAULT_FX_PATH", "MAX_AGE", "NO_APPROVED_SOURCE", "FxSnapshot",
    "FxSnapshotError", "FxSnapshotInvalid", "FxRateStale", "load_fx_snapshot",
]

DEFAULT_FX_PATH = (
    Path(__file__).resolve().parent.parent
    / "crossborder-iq-data" / "12_live_data" / "fx_latest.json"
)
MAX_AGE = timedelta(hours=72)
BASE = "INR"
CONVENTION = "INR per 1 unit of foreign currency"
SOURCE_MARK = "European Central Bank"
NO_APPROVED_SOURCE: tuple[str, ...] = ("AED",)


class FxSnapshotError(ValueError):
    """The snapshot cannot be used."""


class FxSnapshotInvalid(FxSnapshotError):
    """Missing, unreadable, or breaks a rule about its contents."""


class FxRateStale(FxSnapshotError):
    """The observation date is more than 72 hours old."""


@dataclass(frozen=True)
class FxSnapshot:
    """Checked rates. A value is passed on as found so that a bad one is
    reported as ``invalid_rate`` by ``quote_invoice_routes``."""

    rates: dict[str, object]
    as_of: date
    retrieved_at: Optional[str]
    source: str
    rate_type: str

    @property
    def stale_after(self) -> datetime:
        return datetime.combine(self.as_of, time(), timezone.utc) + MAX_AGE


def _day(value: object) -> date:
    if not isinstance(value, str):
        raise FxSnapshotInvalid("The FX snapshot has no as_of date.")
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise FxSnapshotInvalid("The FX snapshot as_of is not a YYYY-MM-DD date.") from None


def load_fx_snapshot(
    path: Optional[Union[str, Path]] = None, *, now: Optional[datetime] = None
) -> FxSnapshot:
    """Load ``path`` (default: the canonical file) and apply every rule.

    Raises:
        FxSnapshotInvalid, FxRateStale: with a message that holds no file path.
    """
    source_path = Path(path) if path is not None else DEFAULT_FX_PATH
    try:
        data = json.loads(
            source_path.read_text(encoding="utf-8"),
            parse_float=Decimal, parse_int=Decimal, parse_constant=Decimal)
    except (OSError, ValueError):
        raise FxSnapshotInvalid("The FX snapshot file is missing or unreadable.") from None
    if not isinstance(data, dict) or not isinstance(data.get("rates"), dict):
        raise FxSnapshotInvalid("The FX snapshot has no 'rates' object.")
    if data.get("base") != BASE:
        raise FxSnapshotInvalid("The FX snapshot base currency must be INR.")
    if data.get("quote_convention") != CONVENTION:
        raise FxSnapshotInvalid(f"The FX quote convention must be '{CONVENTION}'.")
    if data.get("status") != "live":
        raise FxSnapshotInvalid("Cached or fallback FX snapshots are not used.")
    source = data.get("source")
    if not isinstance(source, str) or SOURCE_MARK not in source:
        raise FxSnapshotInvalid("The FX source must be European Central Bank reference rates.")

    entries = data["rates"]
    usd = entries.get("USD_INR")
    as_of = _day(data.get("as_of") or (usd.get("as_of") if isinstance(usd, dict) else None))
    current = now or datetime.now(timezone.utc)
    observed = datetime.combine(as_of, time(), timezone.utc)
    if observed > current + timedelta(days=1):
        raise FxSnapshotInvalid("The FX snapshot as_of is in the future.")
    if current - observed > MAX_AGE:
        raise FxRateStale(
            f"FX rates observed on {as_of.isoformat()} are more than 72 hours old.")

    rates: dict[str, object] = {}
    retrieved: Optional[str] = None
    for key, entry in entries.items():
        if not (key.endswith("_INR") and isinstance(entry, dict)):
            continue
        code = key[: -len("_INR")]
        if (code in NO_APPROVED_SOURCE or entry.get("status") != "live"
                or entry.get("as_of") != as_of.isoformat()):
            continue
        rates[code] = entry.get("value")
        if code == "USD":
            value = entry.get("retrieved_at") or entry.get("fetched_at")
            retrieved = value if isinstance(value, str) else None
    rate_type = data.get("rate_type")
    return FxSnapshot(rates, as_of, retrieved, source,
                      rate_type if isinstance(rate_type, str) else "unspecified")
