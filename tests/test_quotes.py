"""POST /quotes against the REAL Backend A package (no mocks of it).

Rates below are invented test values, not market rates. Tests marked
``needs_a`` are skipped when backend/route_quotes.py is not present.
Set CBIQ_DEMO_DIR to the Data team's 07_synthetic_demo_data folder to
also check the historical baseline.
"""

import csv
import importlib
import importlib.util
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services import quotes as quote_service

client = TestClient(app)
HAVE_A = importlib.util.find_spec("backend.route_quotes") is not None
needs_a = pytest.mark.skipif(not HAVE_A, reason="Backend A (PR #3) is not present")

RATES = {"USD": "83", "EUR": "90", "GBP": "105", "SGD": "62", "JPY": "0.5736",
         "AED": "22.6", "AUD": "55", "CAD": "61"}
TODAY = datetime.now(timezone.utc).date().isoformat()
#: Priced in demo mode. GBP and SGD are never priced; AED has no FX source.
CURRENCIES = ["USD", "EUR", "JPY", "AUD", "CAD"]


def write_rates(path, rates=RATES, dates=None, as_of=TODAY, **top):
    """A canonical-layout file of invented rates. Raw text allows NaN or zero."""
    entries = ",".join(
        f'"{c}_INR":{{"value":{v},"as_of":"{(dates or {}).get(c, as_of)}",'
        f'"status":"live","fetched_at":"{as_of}T10:00:00+00:00"}}'
        for c, v in rates.items())
    header = {"base": "INR", "quote_convention": "INR per 1 unit of foreign currency",
              "status": "live", "source": "European Central Bank (invented test values)",
              "rate_type": "test", "as_of": as_of, **top}
    path.write_text(json.dumps(header)[:-1] + f',"rates":{{{entries}}}}}', encoding="utf-8")


@pytest.fixture
def rates_file(monkeypatch, tmp_path):
    """Fresh invented rates, with demo mode on so unconfirmed currencies price."""
    path = tmp_path / "rates.json"
    write_rates(path)
    monkeypatch.setenv(quote_service.FX_ENV_VAR, str(path))
    monkeypatch.setenv(quote_service.DEMO_ENV_VAR, "1")
    return path


@pytest.fixture(autouse=True)
def no_ambient_rates(monkeypatch, tmp_path):
    monkeypatch.setenv(quote_service.FX_ENV_VAR, str(tmp_path / "absent.json"))
    monkeypatch.delenv(quote_service.DEMO_ENV_VAR, raising=False)


def post(currency="USD", amount="1000.00", **extra):
    body = {"invoice_id": "INV-T", "amount": amount, "currency": currency, **extra}
    return client.post("/quotes", json=body)


def error(response):
    return response.status_code, response.json()["error"]["code"]


def money(value):
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


# --- no Backend A needed ---------------------------------------------------

@pytest.mark.parametrize("body", [
    {"amount": 1000, "currency": "USD"}, {"amount": "-1", "currency": "USD"},
    {"amount": "0", "currency": "USD"}, {"amount": "NaN", "currency": "USD"},
    {"amount": "1e3", "currency": "USD"}, {"amount": "1", "currency": "usd"},
    {"amount": "1", "currency": "INR"}, {"amount": "1"}, {"currency": "USD"},
    {"amount": "1", "currency": "USD", "usd_inr_rate": "83"},
    {"amount": "1", "currency": "USD", "invoice_id": "  "},
])
def test_bad_requests(body):
    response = client.post("/quotes", json={"invoice_id": "INV-T", **body})
    assert error(response) == (422, "INVALID_REQUEST")


def test_missing_package_is_explicit(monkeypatch):
    if HAVE_A:
        package = importlib.import_module("backend")
        monkeypatch.delattr(package, "route_quotes", raising=False)
    monkeypatch.setitem(sys.modules, "backend.route_quotes", None)
    assert error(post()) == (503, "PRICING_UNAVAILABLE")
    assert client.get("/health").status_code == 200


def test_openapi_documents_success_and_errors():
    spec = client.get("/openapi.json").json()
    responses = spec["paths"]["/quotes"]["post"]["responses"]
    assert set(responses) == {"200", "422", "503"}
    codes = set()
    for status in ("422", "503"):
        content = responses[status]["content"]["application/json"]
        assert content["schema"]["$ref"].endswith("/ErrorResponse")
        codes |= set(content["examples"])
    schema = spec["components"]["schemas"]
    assert codes == set(schema["ErrorDetail"]["properties"]["code"]["enum"])
    quote = schema["ProviderQuoteOut"]["properties"]
    assert {"provider_id", "provider_name", "total_rupee_outlay"} <= set(quote)
    assert quote["total_rupee_outlay"]["type"] == "string"


# --- real Backend A --------------------------------------------------------

@needs_a
@pytest.mark.parametrize("currency", CURRENCIES)
def test_each_currency_breakdown(rates_file, currency):
    from backend.provider_configs import load_canonical_pricing
    pricing = load_canonical_pricing()
    by_id = {p.provider_id: p for p in pricing.providers}
    body = post(currency).json()
    amount, usd, rate = Decimal("1000.00"), Decimal(RATES["USD"]), Decimal(RATES[currency])
    assert {q["provider_id"] for q in body["quotes"]} == set(by_id)
    for q in body["quotes"]:
        p = by_id[q["provider_id"]]
        assert q["provider_name"] == p.provider_name
        # USD fees converted to the invoice currency and then to INR.
        assert Decimal(q["fixed_fee_inr"]) == money(p.fixed_fee_usd * usd)
        assert Decimal(q["intermediary_fee_inr"]) == money(p.intermediary_fee_usd * usd)
        # Percentage fee and markup are NOT converted.
        assert Decimal(q["percentage_fee_inr"]) == money(amount * p.percentage_fee * rate)
        assert Decimal(q["fx_markup_cost_inr"]) == money(amount * rate * p.fx_markup)
    assert body["gst_rate_on_fees"] == str(pricing.tax_rate)
    assert body["fx"]["invoice_inr_rate"] == RATES[currency]


@needs_a
@pytest.mark.parametrize("currency", CURRENCIES)
def test_each_currency_needs_its_own_rate(rates_file, currency):
    write_rates(rates_file, {k: v for k, v in RATES.items() if k != currency})
    response = post(currency)
    assert error(response) == (503, "FX_RATE_UNAVAILABLE")
    assert "quotes" not in response.json()


@needs_a
def test_same_numbers_as_calling_backend_a(rates_file):
    from backend.cost_models import Invoice
    from backend.route_quotes import quote_invoice_routes
    direct = quote_invoice_routes(
        Invoice("INV-T", Decimal("2500.55"), "JPY"),
        {k: Decimal(v) for k, v in RATES.items()}).to_dict()["quotes"]
    for mine, theirs in zip(post("JPY", "2500.55").json()["quotes"], direct, strict=True):
        for key in set(mine) - {"rank"}:
            assert mine[key] == theirs[key]


@needs_a
def test_ranking(rates_file):
    body = post("AUD").json()
    costs = [Decimal(q["total_additional_cost_inr"]) for q in body["quotes"]]
    assert costs == sorted(costs)
    assert [q["rank"] for q in body["quotes"]] == [1, 2, 3, 4]
    assert body["cheapest_provider_id"] == body["quotes"][0]["provider_id"]
    assert body["most_expensive_provider_id"] == body["quotes"][-1]["provider_id"]


def temporary_providers(monkeypatch, tmp_path, change):
    from backend import provider_configs
    data = json.loads(provider_configs.DEFAULT_PROVIDERS_PATH.read_text(encoding="utf-8"))
    change(data)
    path = tmp_path / "providers.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    monkeypatch.setattr(provider_configs, "DEFAULT_PROVIDERS_PATH", path)


@needs_a
def test_providers_json_is_the_only_source(rates_file, monkeypatch, tmp_path):
    before = post().json()["quotes"]
    temporary_providers(monkeypatch, tmp_path,
                        lambda d: d["providers"][0].update(provider_id="NEW", fixed_fee_usd=999))
    after = {q["provider_id"]: q for q in post().json()["quotes"]}
    assert after["NEW"]["fixed_fee_inr"] == "82917.00"
    assert "NEW" not in {q["provider_id"] for q in before}


@needs_a
def test_ties_keep_backend_a_order(rates_file, monkeypatch, tmp_path):
    def same_price(data):
        first = data["providers"][0]
        data["providers"] = [{**first, "provider_id": "Z1", "name": "zeta"},
                             {**first, "provider_id": "A1", "name": "Alpha"}]
    temporary_providers(monkeypatch, tmp_path, same_price)
    assert [q["provider_id"] for q in post().json()["quotes"]] == ["A1", "Z1"]


@needs_a
def test_pricing_loaded_once_per_request(rates_file, monkeypatch):
    from backend import provider_configs, route_quotes
    calls = []
    real = provider_configs.load_canonical_pricing

    def counted(*args, **kwargs):
        calls.append(1)
        return real(*args, **kwargs)

    monkeypatch.setattr(provider_configs, "load_canonical_pricing", counted)
    monkeypatch.setattr(route_quotes, "load_canonical_pricing", counted)
    assert post("EUR").status_code == 200
    assert len(calls) == 1


@needs_a
def test_invalid_pricing_file(rates_file, monkeypatch, tmp_path):
    temporary_providers(monkeypatch, tmp_path, lambda d: d.update(providers=[]))
    response = post()
    assert error(response) == (503, "PRICING_UNAVAILABLE")
    assert str(tmp_path) not in response.text


@needs_a
def test_unsupported_currency_even_without_rates():
    assert error(post("CHF")) == (422, "UNSUPPORTED_CURRENCY")


@needs_a
def test_missing_rate_file():
    response = post("AUD")
    assert error(response) == (503, "FX_SNAPSHOT_INVALID")
    assert "absent.json" not in response.text


@needs_a
@pytest.mark.parametrize("bad", ["0", "-1", "NaN", "Infinity", '"83"', "null", "true"])
@pytest.mark.parametrize("which", ["USD", "EUR"])
def test_invalid_rates(rates_file, which, bad):
    write_rates(rates_file, {**RATES, which: bad})
    assert error(post("EUR")) == (503, "FX_RATE_UNAVAILABLE")


@needs_a
def test_mixed_observation_dates_are_not_used(rates_file):
    write_rates(rates_file, dates={"EUR": "2026-01-02"})
    assert error(post("EUR")) == (503, "FX_RATE_UNAVAILABLE")
    assert post("USD").status_code == 200


@needs_a
@pytest.mark.parametrize("content", ["not json", "[]", '{"rates": 5}'])
def test_unreadable_rate_file(rates_file, content):
    rates_file.write_text(content, encoding="utf-8")
    assert error(post()) == (503, "FX_SNAPSHOT_INVALID")


@needs_a
def test_quoting_changes_no_payment(rates_file):
    before = client.get("/payments?limit=200").json()
    assert post(amount="5.00", currency="USD").status_code == 200
    assert client.get("/payments?limit=200").json() == before


@needs_a
@pytest.mark.skipif(not os.getenv("CBIQ_DEMO_DIR"), reason="demo set not provided")
def test_demo_set_baseline(rates_file):
    """Every historical demo payment reprices exactly with its own rates."""
    with open(Path(os.environ["CBIQ_DEMO_DIR"]) / "payments.csv", encoding="utf-8-sig") as handle:
        rows = list(csv.DictReader(handle))
    wrong, checked = [], 0
    for row in rows:
        if row["currency"] in ("GBP", "SGD"):
            assert error(post(row["currency"])) == (503, "PRICING_NOT_APPROVED")
            continue
        checked += 1
        rates = {"USD": row["usd_inr_rate"], row["currency"]: row["mid_market_rate"]}
        write_rates(rates_file, rates)
        quotes = post(row["currency"], row["amount"]).json()["quotes"]
        mine = next(q for q in quotes if q["provider_id"] == row["provider_id"])
        if Decimal(mine["total_rupee_outlay"]) != Decimal(row["total_debit_inr"]):
            wrong.append(row["payment_id"])
    assert len(rows) == 500 and checked > 0 and wrong == []


# --- approval, confirmation and freshness ------------------------------------

@needs_a
@pytest.mark.parametrize("currency", ["GBP", "SGD"])
@pytest.mark.parametrize("demo", ["0", "1"])
def test_unapproved_pricing_is_never_quoted(rates_file, monkeypatch, currency, demo):
    monkeypatch.setenv(quote_service.DEMO_ENV_VAR, demo)
    response = post(currency)
    assert error(response) == (503, "PRICING_NOT_APPROVED")
    assert "quotes" not in response.json()


@needs_a
@pytest.mark.parametrize("currency", ["USD", "EUR", "JPY"])
def test_unconfirmed_pricing_needs_demo_mode(rates_file, monkeypatch, currency):
    demo = post(currency).json()
    assert (demo["pricing_approval"], demo["confirmed"]) == ("unconfirmed", False)
    monkeypatch.delenv(quote_service.DEMO_ENV_VAR)
    assert error(post(currency)) == (503, "CONFIRMATION_PENDING")


@needs_a
@pytest.mark.parametrize("currency", ["AUD", "CAD"])
def test_data_approved_currencies_quote_without_demo_mode(rates_file, monkeypatch, currency):
    monkeypatch.delenv(quote_service.DEMO_ENV_VAR)
    body = post(currency).json()
    assert (body["pricing_approval"], body["confirmed"]) == ("data_approved_synthetic", True)
    assert body["data_is_synthetic"] is True
    assert body["fx"]["as_of"] == TODAY and body["fx"]["retrieved_at"].startswith(TODAY)


@needs_a
def test_aed_has_no_approved_fx_source(rates_file):
    assert error(post("AED")) == (503, "FX_RATE_UNAVAILABLE")


@needs_a
def test_stale_rates_are_refused_even_in_demo_mode(rates_file):
    old = (datetime.now(timezone.utc).date() - timedelta(days=4)).isoformat()
    write_rates(rates_file, as_of=old)
    assert error(post("AUD")) == (503, "FX_RATE_STALE")


@needs_a
@pytest.mark.parametrize("change", [
    {"base": "USD"}, {"quote_convention": "foreign per INR"}, {"status": "cached"}])
def test_bad_snapshot_is_refused(rates_file, change):
    write_rates(rates_file, **change)
    assert error(post("AUD")) == (503, "FX_SNAPSHOT_INVALID")
