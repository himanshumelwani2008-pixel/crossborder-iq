"""POST /payments records the exact quote POST /quotes returned. All values invented."""

import hashlib
import json
import sqlite3
from datetime import datetime, timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services import payment_store, quote_store
from app.services import quotes as quote_service
from tests.test_quotes import RATES, write_rates

client = TestClient(app)
REQUEST = {"invoice_id": "INV-L1", "amount": "1000.00", "currency": "USD"}
PAYER = {"supplier_id": "SUP-L1", "supplier_name": "Invented Supplier", "provider_id": "PROV_A"}


@pytest.fixture(autouse=True)
def rates(monkeypatch, tmp_path):
    path = tmp_path / "rates.json"
    write_rates(path)
    monkeypatch.setenv(quote_service.FX_ENV_VAR, str(path))
    monkeypatch.delenv(quote_service.FX_MAX_AGE_ENV_VAR, raising=False)
    monkeypatch.delenv(quote_store.TTL_ENV_VAR, raising=False)
    monkeypatch.setattr("app.loaders.priority3.current_dataset", lambda: None)
    payment_store.reset()
    return path


def get_quote(**changes):
    response = client.post("/quotes", json={**REQUEST, **changes})
    assert response.status_code == 200, response.text
    return response.json()


def pay(quote, **changes):
    body = {**REQUEST, **PAYER, "quote_id": quote["quote_id"],
            "quote_digest": quote["quote_digest"], **changes}
    return client.post("/payments", json=body)


def error(response):
    return response.status_code, response.json()["error"]["code"]


def api_payments():
    return client.get("/payments?source_generation=api").json()["total"]


def route(quote, provider_id=PAYER["provider_id"]):
    return next(q for q in quote["quotes"] if q["provider_id"] == provider_id)


def test_saved_quote_holds_everything_needed(isolated_database):
    quote = get_quote(currency="JPY", amount="150000")
    assert quote["quote_id"].startswith("QTE-")
    assert (quote["invoice_id"], quote["amount"], quote["currency"]) == ("INV-L1", "150000", "JPY")
    assert quote["pricing_approval"] == "project_supported_unconfirmed" and quote["confirmed"] is False
    assert quote["fx"]["usd_inr_rate"] == RATES["USD"] and quote["fx"]["invoice_inr_rate"] == RATES["JPY"]
    assert quote["fx"]["as_of"] and quote["fx"]["freshness_policy"] == "not_established"
    for item in quote["quotes"]:
        assert item["provider_id"] and item["provider_name"]
        for field in ("fx_markup_cost_inr", "fixed_fee_inr", "percentage_fee_inr",
                      "intermediary_fee_inr", "tax_amount_inr", "total_fee_cost_inr",
                      "total_additional_cost_inr", "total_rupee_outlay", "true_cost_percentage"):
            assert Decimal(item[field]) >= 0
    created, expires = (datetime.fromisoformat(quote[k]) for k in ("created_at", "expires_at"))
    assert expires - created == quote_store.DEFAULT_TTL
    # The digest is SHA-256 of exactly what was stored.
    with sqlite3.connect(isolated_database) as connection:
        body, digest = connection.execute(
            "SELECT body, digest FROM quotes WHERE quote_id = ?", (quote["quote_id"],)).fetchone()
    canonical = json.dumps(json.loads(body), sort_keys=True, separators=(",", ":"))
    assert digest == quote["quote_digest"] == hashlib.sha256(canonical.encode()).hexdigest()
    assert {k: v for k, v in quote.items() if k != "quote_digest"} == json.loads(body)


def test_payment_records_the_quote_not_a_new_price(rates):
    quote = get_quote()
    write_rates(rates, {**RATES, "USD": "95"})  # the rate moves after quoting
    fresh = get_quote(invoice_id="INV-OTHER")
    assert route(fresh)["total_rupee_outlay"] != route(quote)["total_rupee_outlay"]
    payment = pay(quote).json()
    assert payment["total_debit_inr"] == route(quote)["total_rupee_outlay"]
    assert payment["total_cost_inr"] == route(quote)["total_additional_cost_inr"]
    assert payment["fees_incl_gst_inr"] == route(quote)["total_fee_cost_inr"]
    assert payment["mid_market_rate"] == quote["fx"]["invoice_inr_rate"]
    assert payment["quote_id"] == quote["quote_id"]


def test_payment_never_calls_the_pricing_code(monkeypatch):
    quote = get_quote()

    def refuse(*args, **kwargs):
        raise AssertionError("payment creation priced the invoice again")

    from backend import route_quotes
    monkeypatch.setattr(quote_service, "price", refuse)
    monkeypatch.setattr(route_quotes, "quote_invoice_routes", refuse)
    assert pay(quote).status_code == 201


@pytest.mark.parametrize("changes, field", [
    ({"invoice_id": "INV-L2"}, "invoice_id"), ({"amount": "1000.01"}, "amount"),
    ({"currency": "EUR"}, "currency"),
])
def test_mismatched_request_is_refused(changes, field):
    quote = get_quote()
    response = pay(quote, **changes)
    assert error(response) == (409, "QUOTE_MISMATCH") and field in response.json()["error"]["message"]
    assert api_payments() == 0
    assert pay(quote).status_code == 201  # a refused attempt does not use up the quote


def test_same_amount_written_differently_is_accepted():
    assert pay(get_quote(), amount="1000").status_code == 201


def test_digest_from_another_quote_is_refused():
    first, second = get_quote(), get_quote()
    assert error(pay(first, quote_digest=second["quote_digest"])) == (409, "QUOTE_MISMATCH")


def test_unknown_quote():
    quote = get_quote()
    assert error(pay(quote, quote_id="QTE-" + "0" * 32)) == (404, "QUOTE_NOT_FOUND")


@pytest.mark.parametrize("bad", ["", "QTE-123", "qte-" + "a" * 32])
def test_badly_formed_quote_id(bad):
    assert error(pay(get_quote(), quote_id=bad)) == (422, "INVALID_REQUEST")


def test_expired_quote(monkeypatch):
    quote = get_quote()
    expires = datetime.fromisoformat(quote["expires_at"])
    monkeypatch.setattr(quote_store, "now", lambda: expires - timedelta(seconds=1))
    later = get_quote(invoice_id="INV-L9")
    monkeypatch.setattr(quote_store, "now", lambda: expires)
    assert error(pay(quote)) == (409, "QUOTE_EXPIRED")
    assert api_payments() == 0
    assert pay(later, invoice_id="INV-L9").status_code == 201


def test_validity_window_is_configurable(monkeypatch):
    monkeypatch.setenv(quote_store.TTL_ENV_VAR, "60")
    quote = get_quote()
    window = datetime.fromisoformat(quote["expires_at"]) - datetime.fromisoformat(quote["created_at"])
    assert window == timedelta(seconds=60)
    monkeypatch.setenv(quote_store.TTL_ENV_VAR, "soon")
    response = client.post("/quotes", json=REQUEST)
    assert error(response) == (503, "CONFIGURATION_INVALID")


def test_saved_quote_cannot_be_changed_or_deleted(isolated_database):
    quote = get_quote()
    with sqlite3.connect(isolated_database) as connection:
        for statement in ("UPDATE quotes SET body = '{}'", "DELETE FROM quotes"):
            with pytest.raises(sqlite3.IntegrityError, match="saved quotes cannot"):
                connection.execute(statement)
    assert pay(quote).status_code == 201


def test_altered_record_is_refused(isolated_database):
    quote = get_quote()
    with sqlite3.connect(isolated_database) as connection:
        connection.execute("DROP TRIGGER quotes_are_immutable")  # simulate a change made anyway
        body = json.loads(connection.execute("SELECT body FROM quotes").fetchone()[0])
        body["quotes"][0]["total_rupee_outlay"] = "1.00"
        connection.execute("UPDATE quotes SET body = ?", (json.dumps(body),))
    assert error(pay(quote)) == (409, "QUOTE_INTEGRITY_FAILED")
    assert api_payments() == 0


def test_quote_refused_once_pricing_is_no_longer_enabled(monkeypatch):
    quote = get_quote()
    from backend import provider_configs
    monkeypatch.setattr(provider_configs, "PRICING_ENABLED_CURRENCIES", ("EUR", "JPY"))
    assert error(pay(quote)) == (409, "QUOTE_UNAVAILABLE")
    assert api_payments() == 0


def test_disabled_currency_never_gets_a_quote_to_pay_with():
    for currency in ("GBP", "SGD", "AED", "AUD", "CAD"):
        assert error(client.post("/quotes", json={**REQUEST, "currency": currency})) == (
            503, "PRICING_NOT_APPROVED")


def test_unknown_provider():
    assert error(pay(get_quote(), provider_id="NOBODY")) == (422, "UNKNOWN_PROVIDER")


def test_one_payment_per_quote():
    quote = get_quote()
    first = pay(quote).json()
    assert error(pay(quote)) == (409, "DUPLICATE_PAYMENT")  # same invoice still active
    client.post(f"/payments/{first['payment_id']}/status", json={"status": "FAILED", "reason": "test"})
    assert error(pay(quote)) == (409, "QUOTE_ALREADY_USED")
    assert pay(get_quote()).status_code == 201  # a new quote for the same invoice works


def test_payment_needs_a_quote():
    response = client.post("/payments", json={**REQUEST, **PAYER})
    assert error(response) == (422, "INVALID_REQUEST")
    assert "quote_id" in response.json()["error"]["message"]
