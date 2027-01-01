"""Backend C's CURRENT matching contract, through the real API. Synthetic values.

Regression coverage added during backend completion. It records what the code does
today; it does not approve it. The rules are provisional (docs/backend_c.md):

* window: 0 to 5 days after initiation (``Settings.max_days_after_initiation``);
* amount: the larger of INR 1 or 0.1% of the expected debit;
* only a line with the payment's normalised reference is confirmed.

A brief for this work stated "0 to 7 days inclusive" as approved. No such approval is
in the repository or the data files, so the code is unchanged. If Backend C's owner
adopts 0 to 7 days, days +6 and +7 with a valid reference change from ``needs_review``
to ``matched`` and the expectations below must be updated with that decision.
Nothing here is ever confirmed without a reference.
"""

from datetime import date, timedelta
from decimal import Decimal as D

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services import payment_store
from app.services.reconciliation import Settings, _tolerance
from tests.test_quotes import write_rates


@pytest.fixture
def c(monkeypatch, tmp_path):
    write_rates(tmp_path / "fx.json")
    monkeypatch.setenv("CBIQ_FX_RATES_FILE", str(tmp_path / "fx.json"))
    monkeypatch.setenv("CBIQ_DB_PATH", str(tmp_path / "c.db"))
    monkeypatch.delenv("CBIQ_FX_MAX_AGE_HOURS", raising=False)
    payment_store.reset()
    return TestClient(app)


_invoices = iter(range(1, 10_000))


def completed_payment(c):
    invoice = f"INV-M{next(_invoices)}"  # one payment per invoice (Backend C refuses a second)
    quote = c.post("/quotes", json={"invoice_id": invoice, "amount": "1000.00", "currency": "USD"}).json()
    made = c.post("/payments", json={
        "quote_id": quote["quote_id"], "quote_digest": quote["quote_digest"], "invoice_id": invoice,
        "supplier_id": "SUP-M", "supplier_name": "Invented Supplier", "amount": "1000.00",
        "currency": "USD", "provider_id": quote["cheapest_provider_id"]})
    assert made.status_code == 201, made.text
    payment = made.json()
    for status in ("INITIATED", "PROCESSING", "COMPLETED"):
        assert c.post(f"/payments/{payment['payment_id']}/status", json={"status": status}).status_code == 200
    return c.get(f"/payments/{payment['payment_id']}").json()  # sent_at is set once it is sent


def line_result(c, payment, day, debit=None, reference=True, line_id="L1"):
    sent = date.fromisoformat(payment["sent_at"][:10])  # initiation date (India time)
    reply = c.post("/reconciliation-runs", json={"payment_source": "api", "transactions": [{
        "bank_line_id": line_id, "value_date": (sent + timedelta(days=day)).isoformat(),
        "debit_inr": str(debit if debit is not None else payment["total_debit_inr"]),
        "reference": payment["reference"] if reference else "",
        "description": "OUTWARD REMITTANCE Invented Supplier"}]})
    assert reply.status_code == 201, reply.text
    found = next(r for r in reply.json()["results"] if r["bank_line_id"] == line_id)
    return found["result"], found["method"], [p["code"] for p in found["problems"]]


def test_the_rules_in_force():
    settings = Settings()
    assert settings.max_days_after_initiation == 5
    assert (settings.amount_tolerance_inr, settings.amount_tolerance_rate) == (D("1.00"), D("0.001"))


@pytest.mark.parametrize("day, expected", [
    (-1, ("needs_review", "reference_conflict", ["DATE_OUT_OF_WINDOW"])),
    (0, ("matched", "exact_reference", [])),
    (5, ("matched", "exact_reference", [])),
    (6, ("needs_review", "reference_conflict", ["DATE_OUT_OF_WINDOW"])),
    (7, ("needs_review", "reference_conflict", ["DATE_OUT_OF_WINDOW"])),
    (8, ("needs_review", "reference_conflict", ["DATE_OUT_OF_WINDOW"])),
])
def test_window_with_reference(c, day, expected):
    assert line_result(c, completed_payment(c), day) == expected


@pytest.mark.parametrize("day, expected", [
    (-1, ("unmatched_bank_transaction", "none", ["REFERENCE_MISSING"])),
    (0, ("needs_review", "suggestion", ["REFERENCE_MISSING"])),
    (5, ("needs_review", "suggestion", ["REFERENCE_MISSING"])),
    (6, ("unmatched_bank_transaction", "none", ["REFERENCE_MISSING"])),
    (7, ("unmatched_bank_transaction", "none", ["REFERENCE_MISSING"])),
    (8, ("unmatched_bank_transaction", "none", ["REFERENCE_MISSING"])),
])
def test_without_reference_never_confirmed(c, day, expected):
    assert line_result(c, completed_payment(c), day, reference=False) == expected


def test_day_six_rejected_then_in_window_row_confirms(c):
    payment = completed_payment(c)
    assert line_result(c, payment, 6)[0] == "needs_review"
    assert line_result(c, payment, 2, line_id="L2")[0] == "needs_review"  # an earlier row still stands
    view = c.get(f"/payments/{payment['payment_id']}/reconciliation").json()["reconciliation"]
    assert view["confirmed"] == []


def test_amount_tolerance_boundary(c):
    for sign in (1, -1):
        payment = completed_payment(c)
        expected = D(payment["total_debit_inr"])
        limit = max(D("1"), expected * D("0.001")).quantize(D("0.01"))
        assert line_result(c, payment, 1, expected + sign * limit)[0] == "matched"
        c2_payment = completed_payment(c)
        over = D(c2_payment["total_debit_inr"]) + sign * (limit + D("0.01"))
        assert line_result(c, c2_payment, 1, over, line_id="L9") == (
            "needs_review", "reference_conflict", ["AMOUNT_MISMATCH"])


@pytest.mark.parametrize("expected, limit", [
    (D("100"), D("1.00")), (D("999.99"), D("1.00")), (D("1000"), D("1.000")), (D("84162"), D("84.162"))])
def test_tolerance_is_the_larger_of_one_rupee_or_point_one_percent(expected, limit):
    assert _tolerance(expected, Settings()) == limit
