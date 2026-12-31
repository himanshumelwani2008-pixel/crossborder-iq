"""Read INR-per-unit rates from a Data team rate file. No rate is invented.

Set CBIQ_FX_RATES_FILE to one file in the Data team's live-rate layout.
There is deliberately no default: no source has been confirmed as
authoritative. The file is read on every request.

Only rates observed on the same date as the USD rate are used, so one quote
never mixes observation dates.
"""

import json
import os
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path

ENV_VAR = "CBIQ_FX_RATES_FILE"


class RatesUnreadable(Exception):
    """The configured rate file cannot be used."""


@dataclass(frozen=True)
class Snapshot:
    # Values are passed on as found; Backend A rejects invalid ones.
    rates: dict[str, object] = field(default_factory=dict)
    as_of: str | None = None
    source: str | None = None
    rate_type: str | None = None
    file_status: str | None = None
    configured: bool = True


def _text(value: object) -> str | None:
    return value if isinstance(value, str) and value else None


def load_snapshot() -> Snapshot:
    path = os.getenv(ENV_VAR)
    if not path:
        return Snapshot(configured=False)
    try:
        data = json.loads(
            Path(path).read_text(encoding="utf-8"),
            parse_float=Decimal, parse_int=Decimal, parse_constant=Decimal)
    except (OSError, ValueError):
        raise RatesUnreadable("The FX rate file cannot be read") from None
    entries = data.get("rates") if isinstance(data, dict) else None
    if not isinstance(entries, dict):
        raise RatesUnreadable("The FX rate file has no 'rates' object")

    usd = entries.get("USD_INR")
    as_of = _text(usd.get("as_of")) if isinstance(usd, dict) else None
    rates: dict[str, object] = {}
    for key, entry in entries.items():
        if (key.endswith("_INR") and isinstance(entry, dict)
                and as_of is not None and entry.get("as_of") == as_of):
            rates[key.removesuffix("_INR")] = entry.get("value")
    return Snapshot(
        rates=rates, as_of=as_of, source=_text(data.get("source")),
        rate_type=_text(data.get("rate_type")), file_status=_text(data.get("status")))
