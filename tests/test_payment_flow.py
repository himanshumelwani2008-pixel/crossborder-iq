"""Created payments, status tracking and saved reconciliation. All values invented."""

from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services import payment_store
from app.services import quotes as quote_service
from tests.test_quotes import write_rates

client = TestClient(app)
IST = timezone(timedelta(hours=5, minutes=30))
BODY = {"invoice_id": "INV-F1", "supplier_id": "SUP-F1", "supplier_name": "Invented Supplier",
        "amount": "1000.00", "currency": "USD", "provider_id": "PROV_B",
        "beneficiary_account": "TEST-ACCOUNT-1"}


@pytest.fixture(autouse=True)
def fresh_rates(monkeypatch, tmp_path):
    path = tmp_path / "rates.json"
    write_rates(path)
    monkeypatch.setenv(quote_service.FX_ENV_VAR, str(path))
    monkeypatch.delenv(quote_service.FX_MAX_AGE_ENV_VAR, raising=False)
    monkeypatch.delenv("CBIQ_INTERNAL_API_KEY", raising=False)
    monkeypatch.setenv("CBIQ_PRIORITY3_DIR", str(tmp_path))  # replaced where needed
    monkeypatch.setattr("app.loaders.priority3.current_dataset", lambda: None)
    payment_store.reset()


def quoted(**changes):
    """A saved quote for BODY's invoice (or the changed one)."""
    request = {k: {**BODY, **changes}[k] for k in ("invoice_id", "amount", "currency")}
    response = client.post("/quotes", json=request)
    assert response.status_code == 200, response.text
    return response.json()


def create(quote=None, **changes):
    """POST /payments from a saved quote; ``changes`` alter the payment request only."""
    quote = quote or quoted()
    return client.post("/payments", json={
        **BODY, "quote_id": quote["quote_id"], "quote_digest": quote["quote_digest"], **changes})


def move(payment_id, status, reason=None):
    return client.post(f"/payments/{payment_id}/status",
                       json={"status": status, "reason": reason})


def initiated():
    payment = create().json()
    assert move(payment["payment_id"], "INITIATED").status_code == 200
    return client.get(f"/payments/{payment['payment_id']}").json()


def line(payment, line_id="L1", **changes):
    return {"bank_line_id": line_id, "value_date": datetime.now(IST).date().isoformat(),
            "debit_inr": payment["total_debit_inr"], "reference": payment["reference"],
            "description": "OUTWARD REMITTANCE Invented Supplier", **changes}


def run(transactions, source="api"):
    response = client.post("/reconciliation-runs",
                           json={"payment_source": source, "transactions": transactions})
    assert response.status_code == 201, response.text
    return response.json()


def latest(payment_id):
    return client.get(f"/payments/{payment_id}/reconciliation").json()["reconciliation"]


def test_create_takes_costs_from_the_quote():
    quote = quoted()
    route = next(q for q in quote["quotes"] if q["provider_id"] == "PROV_B")
    response = create(quote)
    assert response.status_code == 201
    payment = response.json()
    assert payment["payment_id"].startswith("PAY-") and payment["status"] == "CREATED"
    assert payment["total_debit_inr"] == route["total_rupee_outlay"]
    assert payment["expected_debit_inr"] == payment["total_debit_inr"]
    assert payment["total_cost_inr"] == route["total_additional_cost_inr"]
    assert payment["pricing_approval"] == "project_supported_unconfirmed"
    assert payment["quote_id"] == quote["quote_id"]
    assert payment["sent_at"] is None and payment["credited_date"] is None
    assert "TEST-ACCOUNT" not in response.text


@pytest.mark.parametrize("changes, status, code", [
    ({"currency": "GBP"}, 409, "QUOTE_MISMATCH"),
    ({"currency": "AUD"}, 409, "QUOTE_MISMATCH"),
    ({"provider_id": "NOBODY"}, 422, "UNKNOWN_PROVIDER"),
])
def test_refused_creation_stores_nothing(changes, status, code):
    response = create(**changes)
    assert (response.status_code, response.json()["error"]["code"]) == (status, code)
    assert client.get("/payments?source_generation=api").json()["total"] == 0


def test_client_cannot_supply_amounts_of_money():
    response = create(total_debit_inr="987654.32")
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "INVALID_REQUEST"
    assert "987654" not in response.text


def test_duplicate_active_invoice_until_it_fails():
    first = create().json()
    duplicate = create()
    assert duplicate.json()["error"]["code"] == "DUPLICATE_PAYMENT"
    move(first["payment_id"], "FAILED", "invented reason")
    assert create().status_code == 201


def test_status_history_and_refused_transition():
    payment = initiated()
    assert payment["sent_at"] is not None
    refused = move(payment["payment_id"], "CREATED")
    assert refused.json()["error"]["code"] == "TRANSITION_NOT_ALLOWED"
    history = client.get(f"/payments/{payment['payment_id']}/status").json()["history"]
    assert [h["status"] for h in history] == ["CREATED", "INITIATED"]


def test_account_needs_the_internal_key(monkeypatch):
    payment_id = create().json()["payment_id"]
    monkeypatch.setenv("CBIQ_INTERNAL_API_KEY", "test-key")
    for headers in ({}, {"X-Internal-Key": "wrong"}):
        assert "TEST-ACCOUNT" not in client.get("/payments", headers=headers).text
        assert "beneficiary" not in client.get(f"/payments/{payment_id}", headers=headers).text
    good = {"X-Internal-Key": "test-key"}
    one = client.get(f"/payments/{payment_id}", headers=good).json()
    assert one["beneficiary_account"] == "TEST-ACCOUNT-1"
    listed = client.get("/payments?source_generation=api", headers=good).json()["items"]
    assert listed[0]["beneficiary_account"] == "TEST-ACCOUNT-1"


def test_matched_run_is_saved_and_retrievable():
    payment = initiated()
    saved = run([line(payment)])
    assert saved["rules_version"] == "c-rules-1.1"
    assert saved["summary"]["matched"] == 1
    assert client.get(f"/reconciliation-runs/{saved['run_id']}").json() == saved
    view = latest(payment["payment_id"])
    assert view["run_id"] == saved["run_id"] and len(view["confirmed"]) == 1
    assert view["unmatched"] == [] and view["candidates"] == []


def test_a_second_debit_in_a_later_run_removes_confirmation_and_keeps_history():
    payment = initiated()
    first = run([line(payment)])
    second = run([line(payment, debit_inr="1.00")])
    view = latest(payment["payment_id"])
    assert view["run_id"] == second["run_id"] and view["confirmed"] == []
    codes = {p["code"] for r in view["candidates"] for p in r["problems"]}
    assert codes == {"AMOUNT_MISMATCH", "REFERENCE_DUPLICATE"}
    kept = client.get(f"/reconciliation-runs/{first['run_id']}").json()
    assert [r["result"] for r in kept["results"]] == ["matched"]


@pytest.mark.parametrize("changes, code", [
    ({"value_date": "2020-01-01"}, "DATE_OUT_OF_WINDOW"),
    ({"value_date": "31/12/2026"}, "DATE_INVALID"),
    ({"debit_inr": "-5"}, "AMOUNT_INVALID"),
    ({"currency": "USD"}, "CURRENCY_NOT_INR"),
    ({"currency": None}, "CURRENCY_NOT_INR"),
    ({"reference": "SOMEOTHERREF"}, "REFERENCE_NOT_ON_PAYMENT"),
    ({"reference": None}, "REFERENCE_MISSING"),
])
def test_problem_lines_go_to_review_with_a_code(changes, code):
    payment = initiated()
    saved = run([line(payment, **changes)])
    assert saved["summary"]["matched"] == 0
    view = latest(payment["payment_id"])
    assert code in {p["code"] for r in view["candidates"] for p in r["problems"]}


def test_duplicate_bank_reference():
    payment = initiated()
    run([line(payment, "L1"), line(payment, "L2")])
    codes = {p["code"] for r in latest(payment["payment_id"])["candidates"] for p in r["problems"]}
    assert codes == {"REFERENCE_DUPLICATE"}


def test_unmatched_payment_and_unmatched_line():
    payment = initiated()
    saved = run([line(payment, reference="ZZZ", debit_inr="5.00", description="UNRELATED")])
    assert saved["summary"]["unmatched_payment"] == 1
    assert saved["summary"]["unmatched_bank_transaction"] == 1
    assert len(latest(payment["payment_id"])["unmatched"]) == 1
    assert saved["statement_from"] == saved["statement_to"]


def test_not_reconciled_and_unknown():
    payment_id = create().json()["payment_id"]
    assert latest(payment_id) is None
    assert client.get("/payments/PAY-NONE/reconciliation").status_code == 404
    assert client.get("/reconciliation-runs/RUN-NONE").status_code == 404


def test_mock_source_uses_string_ids_in_runs():
    saved = run([], source="mock")
    assert {r["payment_id"] for r in saved["results"]} == {"2", "3"}
    assert latest("2")["unmatched"]


def test_priority3_source_needs_data():
    response = client.post("/reconciliation-runs",
                           json={"payment_source": "priority3", "transactions": []})
    assert response.json()["error"]["code"] == "DATA_UNAVAILABLE"
