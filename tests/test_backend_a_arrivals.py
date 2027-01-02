"""GET /arrival-estimates (Backend A). All history here is invented test data."""

import csv
from datetime import datetime, time

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services import arrivals
from backend.arrival_estimator import compare_arrivals
from backend.arrival_history import parse_settlement_records
from backend.arrival_models import ProviderArrivalConfig

COLUMNS = ["payment_id", "provider_id", "currency", "status", "processing_start_date",
           "credited_date", "business_days_to_arrive"]
# Wed 7 Jan 2026 .. ; Mon-Fri calendar
ROWS = [
    # PROV_A, USD: 1, 1, 2 business days
    ("T1", "PROV_A", "USD", "credited", "2026-01-05", "2026-01-06", "1"),
    ("T2", "PROV_A", "USD", "credited", "2026-01-06", "2026-01-07", "1"),
    ("T3", "PROV_A", "USD", "credited", "2026-01-08", "2026-01-12", "2"),  # over a weekend
    # BANK, USD: 3 business days
    ("T4", "BANK", "USD", "credited", "2026-01-05", "2026-01-08", "3"),
    # not credited: left out
    ("T5", "BANK", "USD", "processing", "2026-01-05", "", ""),
    # day count disagrees with the dates: rejected by the library
    ("T6", "BANK", "USD", "credited", "2026-01-05", "2026-01-06", "4"),
    # a provider that is not in providers.json: no calendar, so rejected
    ("T7", "PROV_Z", "USD", "credited", "2026-01-05", "2026-01-06", "1"),
    # another corridor
    ("T8", "PROV_B", "EUR", "credited", "2026-01-05", "2026-01-07", "2"),
]


def write(path, rows=ROWS, columns=COLUMNS):
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(columns)
        writer.writerows(rows)


@pytest.fixture
def client(monkeypatch, tmp_path):
    path = tmp_path / "payments.csv"
    write(path)
    monkeypatch.setenv(arrivals.HISTORY_ENV_VAR, str(path))
    arrivals._load.cache_clear()
    yield TestClient(app)
    arrivals._load.cache_clear()


def get(client, **params):
    return client.get("/arrival-estimates", params=params)


def by_id(body):
    return {r["provider_id"]: r for r in body["results"]}


def test_estimates_come_from_history_and_the_library(client):
    r = get(client, currency="USD", initiated_at="2026-01-07T10:00:00+05:30")
    assert r.status_code == 200
    body = r.json()
    assert body["corridor"] == "INR-USD" and body["guaranteed"] is False
    # T6 (day count disagrees) and T7 (no calendar for PROV_Z) are rejected
    assert body["history_rows_not_credited"] == 1 and body["history_rows_rejected"] == 2
    a, bank = by_id(body)["PROV_A"], by_id(body)["BANK"]
    assert (a["status"], a["sample_count"], a["processing_date"]) == ("estimated", 3, "2026-01-07")
    assert (a["earliest_arrival"], a["expected_arrival"], a["latest_arrival"]) == (
        "2026-01-08", "2026-01-08", "2026-01-09")
    assert (bank["sample_count"], bank["expected_arrival"]) == (1, "2026-01-12")
    assert a["percentiles"] == {"lower": 10, "expected": 50, "upper": 90, "method": "nearest-rank"}
    assert body["earliest_expected_provider_id"] == "PROV_A"


def test_the_endpoint_adds_no_calculation_of_its_own(client, tmp_path):
    """Same dates as calling Backend A's library directly with the same inputs."""
    start = datetime.fromisoformat("2026-01-09T18:30:00+05:30")  # Friday, after every cut-off
    body = get(client, currency="USD", initiated_at=start.isoformat()).json()
    calendars = arrivals._provider_calendars(arrivals.DEFAULT_PROVIDERS_PATH)
    names = {pid: cfg.provider_name for pid, cfg in calendars}
    records = [{"provider_name": names.get(p, p), "corridor": "INR-" + c, "processing_date": s,
                "arrival_date": d, "settlement_business_days": n}
               for _, p, c, st, s, d, n in ROWS if st == "credited"]
    history = parse_settlement_records(records, [cfg for _, cfg in calendars])
    direct = compare_arrivals(start, [cfg for _, cfg in calendars], history.observations, "INR-USD")
    expected = {r.provider_name: r for r in direct.results}
    for result in body["results"]:
        e = expected[result["provider_name"]].estimate
        assert result["status"] == expected[result["provider_name"]].status.value
        assert result["expected_arrival"] == (e.expected_arrival.isoformat()
                                              if e and e.expected_arrival else None)
        assert result["processing_date"] == (e.processing_date.isoformat() if e else None)
    # Friday after the cut-off: processing starts on Monday
    assert by_id(body)["PROV_A"]["processing_date"] == "2026-01-12"


def test_no_history_means_no_dates(client):
    body = get(client, currency="AED", initiated_at="2026-01-07T10:00:00+05:30").json()
    assert body["earliest_expected_provider_id"] is None
    for result in body["results"]:
        assert result["status"] == "insufficient_data"
        assert result["earliest_arrival"] is None and result["expected_arrival"] is None
        assert result["latest_arrival"] is None and result["sample_count"] == 0


def test_providers_without_corridor_history_are_insufficient(client):
    body = by_id(get(client, currency="USD", initiated_at="2026-01-07T10:00:00+05:30").json())
    assert body["PROV_B"]["status"] == "insufficient_data"  # only EUR history
    assert body["PROV_B"]["expected_arrival"] is None


def test_every_provider_id_is_a_canonical_one(client):
    body = get(client, currency="USD").json()
    assert sorted(r["provider_id"] for r in body["results"]) == ["BANK", "PROV_A", "PROV_B", "PROV_C"]


def test_default_start_is_now(client):
    r = get(client, currency="USD")
    assert r.status_code == 200
    assert datetime.fromisoformat(r.json()["initiated_at"]).tzinfo is not None


def test_calendar_limitation_is_stated(client):
    assert "No holidays are configured" in get(client, currency="USD").json()["calendar_note"]


@pytest.mark.parametrize("params, code", [
    ({"currency": "XYZ"}, "UNSUPPORTED_CURRENCY"),
    ({"currency": "usd"}, "INVALID_REQUEST"),
    ({"currency": "ＵＳＤ"}, "INVALID_REQUEST"),
    ({}, "INVALID_REQUEST"),
    ({"currency": "USD", "initiated_at": "2026-01-07T10:00:00"}, "INVALID_REQUEST"),
    ({"currency": "USD", "initiated_at": "２０２６-01-07T10:00:00+05:30"}, "INVALID_REQUEST"),
    ({"currency": "USD", "initiated_at": "2026-01-07T10:00:00+05:30\u200b"}, "INVALID_REQUEST"),
    ({"currency": "USD", "initiated_at": "2026-02-30T10:00:00+05:30"}, "INVALID_REQUEST"),
    ({"currency": "USD", "initiated_at": "2026-01-07"}, "INVALID_REQUEST"),
    ({"currency": "USD", "initiated_at": "yesterday"}, "INVALID_REQUEST"),
])
def test_bad_requests_are_422(client, params, code):
    r = get(client, **params)
    assert r.status_code == 422
    assert r.json() == {"error": {"code": code, "message": r.json()["error"]["message"]}}
    assert r.json()["error"]["code"] == code


def test_a_start_past_the_supported_range_gives_errors_not_dates(client):
    body = get(client, currency="USD", initiated_at="9999-12-31T23:00:00+00:00").json()
    assert all(r["status"] == "error" and r["expected_arrival"] is None for r in body["results"])


def test_missing_history_is_503(monkeypatch, tmp_path):
    monkeypatch.setenv(arrivals.HISTORY_ENV_VAR, str(tmp_path / "absent.csv"))
    arrivals._load.cache_clear()
    r = get(TestClient(app), currency="USD")
    assert (r.status_code, r.json()["error"]["code"]) == (503, "ARRIVAL_DATA_UNAVAILABLE")
    assert str(tmp_path) not in r.text  # no server paths


def test_history_without_required_columns_is_503(monkeypatch, tmp_path):
    path = tmp_path / "bad.csv"
    write(path, rows=[("T1", "PROV_A", "USD")], columns=["payment_id", "provider_id", "currency"])
    monkeypatch.setenv(arrivals.HISTORY_ENV_VAR, str(path))
    arrivals._load.cache_clear()
    assert get(TestClient(app), currency="USD").status_code == 503


def test_an_edited_history_file_is_reread(client, tmp_path):
    before = by_id(get(client, currency="USD", initiated_at="2026-01-07T10:00:00+05:30").json())
    path = tmp_path / "payments.csv"
    write(path, rows=ROWS[:1])
    import os
    os.utime(path, (1, 1))
    after = by_id(get(client, currency="USD", initiated_at="2026-01-07T10:00:00+05:30").json())
    assert before["PROV_A"]["sample_count"] == 3 and after["PROV_A"]["sample_count"] == 1


def test_bad_cutoff_in_provider_configuration_is_refused(tmp_path):
    path = tmp_path / "providers.json"
    path.write_text('{"providers": [{"provider_id": "BANK", "name": "Bank wire", "cutoff_ist": "２:00"}]}',
                    encoding="utf-8")
    with pytest.raises(ValueError):
        arrivals._provider_calendars(path)


def test_cutoffs_are_read_from_providers_json():
    calendars = dict(arrivals._provider_calendars(arrivals.DEFAULT_PROVIDERS_PATH))
    assert calendars["PROV_A"] == ProviderArrivalConfig(
        provider_name="Provider A", cutoff_time=time(17, 0), timezone="Asia/Kolkata")
    assert calendars["BANK"].cutoff_time == time(14, 0)


def test_route_is_in_openapi():
    schema = TestClient(app).get("/openapi.json").json()
    operation = schema["paths"]["/arrival-estimates"]["get"]
    assert set(operation["responses"]) >= {"200", "422", "503"}
