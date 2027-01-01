"""What Backend B needs from Backend C, run against C's real code in-process.

The ``xfail`` tests reproduce open Backend C defects. They are strict: once C
is fixed they fail as "unexpectedly passed", and the marker should be removed.
"""

import pytest
from fastapi.testclient import TestClient

from app.loaders import priority3
from app.main import app
from app.services import payment_store
from backend.risk_history import InMemoryAssessmentRepository
from backend.risk_service import RiskService
from backend.risk_sources import (
    HttpPaymentService, HttpReconciliationSource, InMemoryReferenceData,
)
from tests.test_priority3 import write
from tests.test_quotes import write_rates

PAYMENT = "P3PAY900001"


@pytest.fixture
def c(monkeypatch, tmp_path):
    payment_store.reset()
    priority3._cached.cache_clear()
    write(tmp_path)
    write_rates(tmp_path / "fx.json")
    monkeypatch.setenv(priority3.ENV_VAR, str(tmp_path))
    monkeypatch.setenv("CBIQ_DB_PATH", str(tmp_path / "c.db"))
    monkeypatch.setenv("CBIQ_FX_RATES_FILE", str(tmp_path / "fx.json"))
    return TestClient(app)


def statement(c, line_id, day, reference="P3REF900001", debit="99999.99"):
    response = c.post("/reconciliation-runs", json={"payment_source": "priority3", "transactions": [
        {"bank_line_id": line_id, "value_date": day, "debit_inr": debit,
         "reference": reference, "description": "Test Supplier 1"}]})
    assert response.status_code == 201, response.text


def fetch(client):
    def get(url, timeout):
        response = client.get(url.removeprefix("http://c"))
        return response.status_code, response.content
    return get


def seen_by_b(c):
    return HttpReconciliationSource("http://c", fetch=fetch(c)).get(PAYMENT)


def test_b_reads_a_confirmed_match(c):
    assert seen_by_b(c) is None
    statement(c, "L1", "2026-01-10")
    assert len(seen_by_b(c).confirmed) == 1


@pytest.mark.xfail(strict=True, reason="Backend C: latest_for hides earlier matches")
def test_a_later_period_does_not_hide_a_confirmed_match(c):
    statement(c, "L1", "2026-01-10")
    statement(c, "L2", "2026-03-10", reference="SOMETHING-ELSE", debit="5.00")
    assert len(seen_by_b(c).confirmed) == 1


def create_again(c, invoice_id):
    quote = c.post("/quotes", json={
        "invoice_id": invoice_id, "amount": "1000.10", "currency": "USD"}).json()
    return c.post("/payments", json={
        "quote_id": quote["quote_id"], "quote_digest": quote["quote_digest"],
        "invoice_id": invoice_id, "supplier_id": "SUP0001", "supplier_name": "Test Supplier 1",
        "amount": "1000.10", "currency": "USD", "provider_id": quote["cheapest_provider_id"]})


@pytest.mark.xfail(strict=True, reason="Backend C: paid Priority 3 invoices are accepted again")
def test_a_paid_dataset_invoice_cannot_be_recorded_again(c):
    assert create_again(c, "P3INV900001").status_code == 409


def test_b_flags_an_invoice_recorded_twice(c):
    created = create_again(c, "P3INV900001")
    if created.status_code != 201:
        pytest.skip("Backend C now refuses the second payment")
    service = RiskService(
        HttpPaymentService("http://c", fetch=fetch(c)), InMemoryReferenceData(),
        InMemoryAssessmentRepository())
    record = service.assess(created.json()["payment_id"])
    assert "MULTIPLE_PAYMENTS_FOR_INVOICE" in {f.code for f in record.risk_factors}


def test_the_same_statement_uploaded_twice_stays_confirmed(c):
    statement(c, "L1", "2026-01-10")
    statement(c, "L1-AGAIN", "2026-01-10")
    assert len(seen_by_b(c).confirmed) == 1


@pytest.mark.xfail(strict=True, reason="Backend C: a second debit in a later run stays matched")
def test_a_second_debit_is_not_shown_as_confirmed(c):
    statement(c, "L1", "2026-01-10")
    statement(c, "L2", "2026-01-11")
    assert not seen_by_b(c).confirmed
