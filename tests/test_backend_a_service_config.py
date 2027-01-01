"""Backend A: service configuration between Backend B and Backend C (CBIQ_BACKEND_C_URL).

Exercises Backend B's real HTTP clients and ``create_app`` without changing them.
Connection tests use a real closed local port (urllib), not a mock. All values invented.
"""

import socket

import pytest
from fastapi.testclient import TestClient

from backend.risk_api import create_app as create_risk_app
from backend.risk_history import InMemoryAssessmentRepository
from backend.risk_records import PaymentData
from backend.risk_service import RiskService
from backend.risk_sources import (
    HttpPaymentService, HttpReconciliationSource, InMemoryPaymentService, InMemoryReferenceData,
    PaymentServiceUnavailable, payment_from_mapping)
from tests.test_end_to_end import reference_data

CSV_PAYMENT = "P-CSV-1"


def closed_port():
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return listener.getsockname()[1]  # closed again on exit: nothing listens there


@pytest.fixture
def data_dir(tmp_path, monkeypatch):
    folder = tmp_path / "data"
    reference_data(folder)
    (folder / "payments.csv").write_text(
        "payment_id,invoice_id,supplier_id,amount,currency\n"
        f"{CSV_PAYMENT},INV-E1,SUP-E,1000.00,AUD\n", encoding="utf-8")
    for name in ("CBIQ_BACKEND_C_URL", "CBIQ_DATA_PREFIX", "CBIQ_INTERNAL_API_KEY",
                 "CBIQ_SCORE_URL", "CBIQ_SCORE_PASSWORD"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("CBIQ_DATA_DIR", str(folder))
    return folder


def recorder(status=404, body=b""):
    calls = []

    def fetch(url, timeout):
        calls.append((url, timeout))
        return status, body
    return fetch, calls


@pytest.mark.parametrize("url", ["127.0.0.1:8000", "localhost:8000", "ftp://c", "c", "file:///tmp/x"])
def test_url_without_http_scheme_is_refused_at_startup(data_dir, monkeypatch, url):
    monkeypatch.setenv("CBIQ_BACKEND_C_URL", url)
    with pytest.raises(ValueError, match="http:// or https://"):
        create_risk_app()


@pytest.mark.parametrize("base, expected", [
    ("http://c", "http://c/payments/P%2F1"),
    ("http://c/", "http://c/payments/P%2F1"),
    ("http://c///", "http://c/payments/P%2F1"),
    ("http://c/api/", "http://c/api/payments/P%2F1"),
])
def test_trailing_slashes_and_path_prefix(base, expected):
    fetch, calls = recorder()
    assert HttpPaymentService(base, fetch=fetch).get_payment("P/1") is None
    assert HttpReconciliationSource(base, fetch=fetch).get("P/1") is None
    assert [url for url, _ in calls] == [expected, expected + "/reconciliation"]


def test_default_timeout_is_passed_on():
    fetch, calls = recorder()
    HttpPaymentService("http://c", fetch=fetch).get_payment("P1")
    assert calls[0][1] == 5.0


@pytest.mark.parametrize("error", [TimeoutError("timed out"), socket.timeout("timed out"),
                                   ConnectionRefusedError(), OSError("network down")])
def test_timeout_and_connection_failures_are_unavailable(error):
    def fetch(url, timeout):
        raise error
    with pytest.raises(PaymentServiceUnavailable):
        HttpPaymentService("http://c", fetch=fetch).get_payment("P1")


def test_unset_url_is_offline_csv_mode(data_dir):
    """Documented behaviour: no URL means Backend B reads the CSV dataset, not Backend C."""
    client = TestClient(create_risk_app())
    response = client.post("/risk/assessments", json={"payment_id": CSV_PAYMENT})
    assert response.status_code == 201


def test_backend_c_down_never_falls_back_to_csv(data_dir, monkeypatch):
    """With a URL set, an unreachable Backend C is 503, even for a payment the CSV holds."""
    monkeypatch.setenv("CBIQ_BACKEND_C_URL", f"http://127.0.0.1:{closed_port()}/")
    client = TestClient(create_risk_app())
    response = client.post("/risk/assessments", json={"payment_id": CSV_PAYMENT})
    assert response.status_code == 503
    assert "No assessment was made" in response.json()["detail"]


PAYMENT = {"payment_id": "PAY-1", "invoice_id": "INV-E1", "supplier_id": "SUP-E",
           "amount": "1000.00", "currency": "AUD", "status": "COMPLETED",
           "sent_at": "2027-01-01T10:00:00+05:30", "total_debit_inr": "55000.00",
           "reference": "REF-1"}


def service_with(reconciliation_fetch):
    payment: PaymentData = payment_from_mapping(PAYMENT)
    return RiskService(InMemoryPaymentService([payment]), InMemoryReferenceData(),
                       InMemoryAssessmentRepository(),
                       reconciliation=HttpReconciliationSource("http://c", fetch=reconciliation_fetch))


@pytest.mark.parametrize("status, body", [
    (500, b""), (503, b""), (200, b"not json"), (200, b'{"payment_id": "PAY-OTHER", "reconciliation": null}'),
    (200, b'{"payment_id": "PAY-1", "reconciliation": {"run_id": "R"}}'),
])
def test_missing_or_broken_evidence_is_never_confirmed(status, body):
    record = service_with(recorder(status, body)[0]).assess("PAY-1")
    assert "reconciliation" in record.checks_not_run
    assert not [f for f in record.risk_factors if f.code.startswith("BANK_")]
    assert record.assessment_status == "INCOMPLETE"


def test_never_reconciled_is_not_checked_not_confirmed():
    record = service_with(recorder(200, b'{"payment_id": "PAY-1", "reconciliation": null}')[0]
                          ).assess("PAY-1")
    assert "reconciliation" in record.checks_not_run
    assert any("Not reconciled" in w for w in record.data_quality_warnings + record.checks_not_run)
