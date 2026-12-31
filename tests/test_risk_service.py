"""Service, history, CSV loading, Backend C and scoring clients. Synthetic data."""

import json
from datetime import date, datetime, timezone
from decimal import Decimal as D

import pytest

from backend.risk_anomaly import AnomalyUnavailable, HttpAnomalyScorer, build_features
from backend.risk_history import InMemoryAssessmentRepository
from backend.risk_records import PaymentData, SupplierData
from backend.risk_service import PaymentNotFound, RiskService
from backend.risk_sources import (
    HttpPaymentService, InMemoryPaymentService, InMemoryReferenceData,
    InvalidPaymentResponse, PaymentServiceUnavailable, load_dataset,
)

FILES = {
    "suppliers.csv": "supplier_id,name,country,currency,bank_account\n"
                     "S1,Demo,US,USD,DEMO-US-11110000\n",
    "invoices.csv": "invoice_id,invoice_number,supplier_id,issue_date,amount,currency\n"
                    "I1,N1,S1,2026-06-01,100,USD\n"
                    "I2,N1,S1,2026-06-05,100,USD\n"
                    "BAD,N3,S1,not-a-date,1,USD\n",
    "payments.csv": "payment_id,invoice_id,supplier_id,amount,currency,reference,"
                    "beneficiary_account,sent_at_ist,status\n"
                    "P1,I1,S1,100,USD,R1,DEMO-US-11110000,2026-06-02 10:00,credited\n"
                    "P2,I2,S1,100,USD,R2,DEMO-US-11110000,2026-06-06 10:00,processing\n",
    "bank_statement.csv": "line_id,value_date,description,reference,debit_inr\n"
                          "L1,2026-06-02,x,R1,8300\n",
}
NOW = datetime(2026, 7, 1, tzinfo=timezone.utc)


@pytest.fixture
def folder(tmp_path):
    for name, text in FILES.items():
        (tmp_path / name).write_text(text, encoding="utf-8")
    return tmp_path


def make(folder, **extra):
    payments, reference = load_dataset(folder)
    ids = iter(f"A{i}" for i in range(100))
    return RiskService(payments, reference, InMemoryAssessmentRepository(),
                       clock=lambda: NOW, new_id=lambda: next(ids), **extra)


def test_loader_reports_bad_rows_and_leaves_files_alone(folder):
    before = {p.name: p.read_bytes() for p in folder.iterdir()}
    service = make(folder)
    assert any("invoices.csv line 4 rejected" in w for w in service.reference.warnings())
    assert service.assess("P2").data_quality_warnings
    assert {p.name: p.read_bytes() for p in folder.iterdir()} == before


def test_repeated_ids_are_ignored_not_guessed(folder):
    with (folder / "payments.csv").open("a") as handle:
        handle.write("P1,I1,S1,999,USD,R9,X1234567,2026-06-09 10:00,credited\n")
    payments, reference = load_dataset(folder)
    assert payments.get_payment("P1") is None
    assert any("P1 is repeated" in w for w in reference.warnings())


def test_empty_dataset(tmp_path):
    for name, text in FILES.items():
        (tmp_path / name).write_text(text.splitlines()[0] + "\n", encoding="utf-8")
    service = make(tmp_path)
    assert service.payments.list_payments() == ()
    with pytest.raises(PaymentNotFound):
        service.assess("P1")


def test_history_is_kept_and_searchable(folder):
    service = make(folder)
    first = service.assess("P2")
    second = service.assess("P2", ["invoice"])
    repo = service.repository
    assert repo.by_payment("P2") == repo.by_invoice("I2") == (first, second)
    assert repo.by_supplier("S1") == (first, second)
    assert repo.get("A0") == first and repo.get("nope") is None
    assert first.risk_score == 60 and second.assessment_id != first.assessment_id
    assert first.assessed_at == NOW and first.input_fingerprint != second.input_fingerprint
    assert "DEMO-US-11110000" not in first.input_snapshot
    with pytest.raises(ValueError):
        repo.add(first)


def test_already_paid_invoice_dated_later_is_still_compared(folder):
    text = FILES["invoices.csv"].replace("I1,N1,S1,2026-06-01", "I1,N1,S1,2026-06-09")
    (folder / "invoices.csv").write_text(text, encoding="utf-8")
    assert "DUPLICATE_INVOICE" in {f.code for f in make(folder).assess("P2").risk_factors}


def test_later_payments_are_not_used_as_history(folder):
    assert "DUPLICATE_INVOICE" not in {f.code for f in make(folder).assess("P1").risk_factors}


@pytest.mark.parametrize("bad", ["", None, 5])
def test_missing_identifier(folder, bad):
    with pytest.raises(ValueError):
        make(folder).assess(bad)


ROW = {"payment_id": "P1", "invoice_id": "I1", "supplier_id": "S1",
       "amount": "100", "currency": "USD"}


def backend_c(status=200, body=None, error=None):
    def fetch(url, timeout):
        if error:
            raise error
        return status, body if isinstance(body, bytes) else json.dumps(body).encode()
    return HttpPaymentService("http://c.test", fetch=fetch)


def test_backend_c_valid_and_not_found():
    assert backend_c(body=ROW).get_payment("P1").amount == D("100")
    assert backend_c(status=404).get_payment("P1") is None


@pytest.mark.parametrize("service", [
    backend_c(error=TimeoutError()), backend_c(error=ConnectionRefusedError()),
    backend_c(status=500),
])
def test_backend_c_unavailable(service):
    with pytest.raises(PaymentServiceUnavailable):
        service.get_payment("P1")


@pytest.mark.parametrize("body", [
    b"<html>", [], {}, {**ROW, "payment_id": "OTHER"},
    {**ROW, "amount": "abc"}, {**ROW, "currency": 5},
])
def test_backend_c_invalid_response(body):
    with pytest.raises(InvalidPaymentResponse):
        backend_c(body=body).get_payment("P1")


def test_history_outage_gives_incomplete_not_low():
    class Down(InMemoryPaymentService):
        def list_payments(self):
            raise PaymentServiceUnavailable("down")
    service = RiskService(Down(), InMemoryReferenceData(), InMemoryAssessmentRepository())
    record = service.assess_payment(PaymentData("P1", "I1", "S1", D("1"), "USD"))
    assert record.assessment_status == "INCOMPLETE" and record.risk_score >= 30


PAY = PaymentData("P1", "I1", "S1", D("100"), "USD", sent_at=datetime(2026, 6, 1, 14),
                  provider_id="BANK", total_debit_inr=D("8400"), mid_market_rate=D("83"),
                  fx_markup_cost_inr=D("40"), fees_incl_gst_inr=D("60"),
                  total_cost_inr=D("100"))


def test_features_need_every_field():
    supplier = SupplierData("S1", country="US")
    features = build_features(PAY, object(), supplier, "S0102")
    assert len(features) == 11 and features["send_hour"] == 14
    assert features["cost_ratio"] == pytest.approx(100 / 8400)
    assert build_features(PAY, object(), supplier, None) is None


def scorer(*answers):
    queue, calls = list(answers), []
    def post(path, body):
        calls.append(path)
        status, payload = queue.pop(0)
        return status, json.dumps(payload).encode()
    return HttpAnomalyScorer("http://s.test", "pw", post=post), calls


GOOD = {"anomaly_score": 0.9, "threshold": 0.5, "review_flag": True}


def test_scorer_logs_in_then_retries():
    client, calls = scorer((401, {}), (200, {}), (200, GOOD))
    assert client.review_flag({}) is True
    assert calls == ["/score", "/auth/login", "/score"]


@pytest.mark.parametrize("answers", [
    [(503, {})], [(401, {}), (401, {})], [(200, {})],
    [(200, {**GOOD, "anomaly_score": 7})], [(200, {**GOOD, "review_flag": "yes"})],
])
def test_scorer_failures(answers):
    with pytest.raises(AnomalyUnavailable):
        scorer(*answers)[0].review_flag({})


def test_scorer_failure_is_a_warning_not_a_result(folder):
    client, _ = scorer((503, {}))
    service = make(folder, scorer=client)
    record = service.assess("P2")
    assert any("Anomaly model" in w for w in record.data_quality_warnings)
