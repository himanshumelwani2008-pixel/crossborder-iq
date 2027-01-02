"""GET /pricing-status (Backend A): read only, same answers as POST /quotes."""

import json

import pytest
from fastapi.testclient import TestClient

from app import db
from app.main import app
from app.services import quotes as quote_service
from tests.test_quotes import write_rates

client = TestClient(app)


@pytest.fixture
def rates(monkeypatch, tmp_path):
    path = tmp_path / "fx.json"
    write_rates(path)
    monkeypatch.setenv(quote_service.FX_ENV_VAR, str(path))
    monkeypatch.delenv(quote_service.FX_MAX_AGE_ENV_VAR, raising=False)
    return path


def by_currency(body):
    return {c["currency"]: c for c in body["currencies"]}


def saved_quotes():
    with db.connect() as connection:
        return connection.execute("SELECT COUNT(*) FROM quotes").fetchone()[0]


def test_status_matches_what_post_quotes_does(rates):
    before = saved_quotes()
    body = client.get("/pricing-status").json()
    assert saved_quotes() == before  # nothing priced is saved
    for code, status in by_currency(body).items():
        reply = client.post("/quotes", json={"invoice_id": "I", "amount": "1", "currency": code})
        assert status["quotable"] == (reply.status_code == 200), code
        if not status["quotable"]:
            assert status["unavailable_code"] == reply.json()["error"]["code"]


def test_policy_is_backend_a_s(rates):
    status = by_currency(client.get("/pricing-status").json())
    assert {c for c, s in status.items() if s["pricing_enabled"]} == {"USD", "EUR", "JPY"}
    assert status["GBP"]["pricing_approval"] == status["SGD"]["pricing_approval"] == \
        "pending_data_confirmation"
    assert {status[c]["pricing_approval"] for c in ("AED", "AUD", "CAD")} == {"pending_written_approval"}
    assert all(s["unavailable_code"] == "PRICING_NOT_APPROVED" for c, s in status.items()
               if c in {"GBP", "SGD", "AED", "AUD", "CAD"})
    assert client.get("/pricing-status").json()["confirmed"] is False


def test_a_missing_rate_is_reported_not_guessed(rates):
    data = json.loads(rates.read_text())
    data["rates"] = {k: v for k, v in data["rates"].items() if not k.startswith("EUR")}
    rates.write_text(json.dumps(data))
    eur = by_currency(client.get("/pricing-status").json())["EUR"]
    assert (eur["rate_in_snapshot"], eur["quotable"], eur["unavailable_code"]) == (
        False, False, "FX_RATE_UNAVAILABLE")


def test_an_unreadable_snapshot_is_reported(monkeypatch, tmp_path):
    bad = tmp_path / "fx.json"
    bad.write_text("{}")
    monkeypatch.setenv(quote_service.FX_ENV_VAR, str(bad))
    body = client.get("/pricing-status").json()
    assert body["fx_problem"] == "FX_SNAPSHOT_INVALID" and body["fx_as_of"] is None
    assert not any(c["quotable"] for c in body["currencies"])
    assert all(c["rate_in_snapshot"] is None for c in body["currencies"])


def test_providers_are_the_canonical_four(rates):
    body = client.get("/pricing-status").json()
    assert [p["provider_id"] for p in body["providers"]] == ["BANK", "PROV_A", "PROV_B", "PROV_C"]
