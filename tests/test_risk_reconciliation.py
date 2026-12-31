"""Statement matching and label-leakage tests. Synthetic data."""

import re
from datetime import date, datetime
from decimal import Decimal as D
from pathlib import Path

import pytest

from backend.risk_history import InMemoryAssessmentRepository
from backend.risk_reconciliation import match_statement
from backend.risk_records import BankLine, PaymentData
from backend.risk_service import RiskService
from backend.risk_sources import load_dataset

NAMES = {"S1": "Elbe Optik GmbH"}
DESC = "OUTWARD REMITTANCE ELBE OPTIK GMBH"


def pay(pid="P1", ref="CBQ1", debit="10000"):
    return PaymentData(pid, "I" + pid, "S1", D("100"), "USD", reference=ref,
                       sent_at=datetime(2026, 6, 1, 10), total_debit_inr=D(debit))


def line(lid="L1", ref="CBQ1", amount="10000", day=2, description=DESC):
    return BankLine(lid, date(2026, 6, day), D(amount), ref, description)


@pytest.mark.parametrize("bank_line, status, owner", [
    (line(), "matched", "P1"),
    (line(amount="10500"), "needs_review", "P1"),
    (line(ref=""), "suggested", "P1"),
    (line(ref="", amount="10500"), "needs_review", "P1"),
    (line(ref="", amount="20000"), "unmatched", None),
    (line(ref="", description="SALARY BATCH"), "unmatched", None),
    (line(ref="", day=20), "unmatched", None),
])
def test_matching(bank_line, status, owner):
    (result,) = match_statement((bank_line,), (pay(),), NAMES)
    assert (result.status, result.payment_id) == (status, owner)


def test_duplicate_reference_needs_review():
    results = match_statement((line(), line("L2")), (pay(),), NAMES)
    assert [r.status for r in results] == ["needs_review", "needs_review"]


def test_each_payment_is_used_once_and_closest_wins():
    lines = (line("L1", "", "10100"), line("L2", "", "10000"))
    first, second = match_statement(lines, (pay(),), NAMES)
    assert first.status == "unmatched" and second.payment_id == "P1"


def test_empty():
    assert match_statement((), (), {}) == ()


def test_engine_never_refers_to_label_files():
    label = re.compile(r"planted|anomaly_labels|answer_key|anomaly_type|is_anomaly")
    for path in Path(__file__).resolve().parents[1].glob("backend/risk_*.py"):
        if path.name != "risk_evaluate.py":
            assert not label.search(path.read_text(encoding="utf-8")), path.name


def test_label_files_do_not_change_results(tmp_path):
    (tmp_path / "suppliers.csv").write_text(
        "supplier_id,name,country,currency,bank_account\nS1,A,US,USD,DEMO-1111\n")
    (tmp_path / "invoices.csv").write_text(
        "invoice_id,invoice_number,supplier_id,issue_date,amount,currency\n"
        "I1,N1,S1,2026-06-01,100,USD\n")
    (tmp_path / "payments.csv").write_text(
        "payment_id,invoice_id,supplier_id,amount,currency\nP1,I1,S1,100,USD\n")

    def run():
        service = RiskService(*load_dataset(tmp_path), InMemoryAssessmentRepository())
        record = service.assess("P1")
        return record.risk_score, record.risk_factors

    before = run()
    for name in ("planted_problems.csv", "bank_statement_answer_key.csv"):
        (tmp_path / name).write_text("payment_id,problem_type\nP1,changed_account\n")
    assert run() == before


def test_pre_payment_ignores_bank_lines(tmp_path):
    from backend.risk_sources import InMemoryPaymentService, InMemoryReferenceData
    reference = InMemoryReferenceData(bank_lines=[line(), line("L2")])
    service = RiskService(InMemoryPaymentService([pay()]), reference,
                          InMemoryAssessmentRepository())

    def found(stage):
        return {f.code for f in service.assess("P1", stage=stage).risk_factors}

    assert "BANK_DUPLICATE_REFERENCE" in found("monitoring")
    assert "BANK_DUPLICATE_REFERENCE" not in found("pre_payment")
    with pytest.raises(ValueError):
        service.assess("P1", stage="later")
