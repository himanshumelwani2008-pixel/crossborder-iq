"""FX snapshot rules (Backend A). The files here are synthetic test input."""

import json
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import pytest

from backend.fx_snapshot import FxRateStale, FxSnapshotInvalid, load_fx_snapshot

NOW = datetime(2026, 12, 29, 12, 0, tzinfo=timezone.utc)


def entry(value, as_of="2026-12-28", status="live"):
    return {"value": value, "as_of": as_of, "status": status,
            "fetched_at": "2026-12-29T10:41:53+00:00"}


def snapshot(tmp_path, **changes):
    data = {
        "base": "INR", "quote_convention": "INR per 1 unit of foreign currency",
        "status": "live", "source": "European Central Bank via Frankfurter provider=ECB",
        "rate_type": "reference_rate", "as_of": "2026-12-28",
        "rates": {"USD_INR": entry(93.4958321626), "JPY_INR": entry(0.575)},
    }
    data.update(changes)
    path = tmp_path / "fx.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def test_valid_snapshot_keeps_exact_values_and_both_times(tmp_path):
    loaded = load_fx_snapshot(snapshot(tmp_path), now=NOW)
    assert loaded.rates["USD"] == Decimal("93.4958321626")
    assert loaded.as_of.isoformat() == "2026-12-28"
    assert loaded.retrieved_at == "2026-12-29T10:41:53+00:00"


@pytest.mark.parametrize("changes", [
    {"base": "USD"}, {"base": None},
    {"quote_convention": "foreign currency per 1 INR"},
    {"status": "cached"}, {"status": "fallback"},
    {"source": "somewhere else"}, {"as_of": "28/12/2026"}, {"rates": []},
])
def test_invalid_snapshot_is_refused(tmp_path, changes):
    with pytest.raises(FxSnapshotInvalid):
        load_fx_snapshot(snapshot(tmp_path, **changes), now=NOW)


def test_no_age_limit_by_default(tmp_path):
    """No freshness policy is established, so none is applied or implied."""
    path = snapshot(tmp_path)
    for later in (timedelta(hours=73), timedelta(days=30), timedelta(days=400)):
        loaded = load_fx_snapshot(path, now=NOW + later)
        assert loaded.rates and loaded.max_age is None
        assert loaded.freshness_policy == "not_established" and loaded.stale_after is None


def test_age_limit_only_when_configured(tmp_path):
    path = snapshot(tmp_path)
    limit = timedelta(hours=10)  # arbitrary test value, not a policy
    edge = datetime(2026, 12, 28, 10, 0, tzinfo=timezone.utc)
    loaded = load_fx_snapshot(path, now=edge, max_age=limit)
    assert loaded.freshness_policy == "configured" and loaded.stale_after == edge
    with pytest.raises(FxRateStale):
        load_fx_snapshot(path, now=edge + timedelta(seconds=1), max_age=limit)


@pytest.mark.parametrize("bad", [timedelta(0), timedelta(hours=-1), 72])
def test_bad_age_limit_is_refused(tmp_path, bad):
    with pytest.raises(ValueError):
        load_fx_snapshot(snapshot(tmp_path), now=NOW, max_age=bad)


def test_no_hard_coded_threshold():
    import backend.fx_snapshot as module
    assert not hasattr(module, "MAX_AGE")
    assert "72" not in Path(module.__file__).read_text(encoding="utf-8")


def test_values_are_decimal_not_float(tmp_path):
    loaded = load_fx_snapshot(snapshot(tmp_path), now=NOW)
    assert all(isinstance(v, Decimal) for v in loaded.rates.values())


def test_future_date_is_refused(tmp_path):
    with pytest.raises(FxSnapshotInvalid):
        load_fx_snapshot(snapshot(tmp_path), now=NOW - timedelta(days=5))


def test_missing_file_message_has_no_path(tmp_path):
    with pytest.raises(FxSnapshotInvalid) as error:
        load_fx_snapshot(tmp_path / "absent.json", now=NOW)
    assert str(tmp_path) not in str(error.value)


def test_other_date_cached_rate_and_aed_are_left_out(tmp_path):
    rates = {"USD_INR": entry(93), "EUR_INR": entry(100, as_of="2026-12-27"),
             "AUD_INR": entry(60, status="cached"), "AED_INR": entry(25)}
    loaded = load_fx_snapshot(snapshot(tmp_path, rates=rates), now=NOW)
    assert set(loaded.rates) == {"USD"}
