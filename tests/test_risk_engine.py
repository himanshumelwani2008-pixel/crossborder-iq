"""Engine tests (factors, scoring, reconciliation). All data is synthetic."""

from dataclasses import replace
from datetime import date, datetime, timedelta
from decimal import Decimal as D

import pytest

from backend.risk_bank import reconcile_locally
from backend.risk_engine import (
    AssessmentInput, EngineSettings, evaluate, unmatched_bank_lines,
)
from backend.risk_models import InvoiceRecord, RiskLevel
from backend.risk_records import BankLine, PaymentData, SupplierData

DOCS = ("invoice", "purchase_order", "shipping_document")
ACC = "DEMO-US-11110000"


def payment(pid="P9", iid="I9", amount="1000", day=20, **extra):
    fields = dict(payment_id=pid, invoice_id=iid, supplier_id="S1", amount=D(amount),
                  currency="USD", reference=f"REF{pid}", beneficiary_account=ACC,
                  sent_at=datetime(2026, 6, day, 10), status="processing",
                  total_debit_inr=D("83000"))
    return PaymentData(**{**fields, **extra})


def invoice(iid="I9", number="N9", amount="1000", day=19, supplier="S1", currency="USD"):
    return InvoiceRecord(iid, supplier, number, D(amount), currency, date(2026, 6, day))


def reconciled(data: dict) -> dict:
    """Turn a test's bank lines into Backend C's result, using C's real rules."""
    lines = data.pop("bank_lines", None)
    others = data.pop("known_references", None) or ()
    if lines is None:
        return data
    mine = data["payment"]
    supplier = data.get("supplier")
    everyone = (mine,) + tuple(
        replace(mine, payment_id=f"OTHER-{n}", reference=ref, total_debit_inr=None)
        for n, ref in enumerate(sorted(set(others) - {mine.reference})))
    names = {supplier.supplier_id: supplier.name} if supplier else {}
    data["reconciliation"] = reconcile_locally(everyone, tuple(lines), names)[mine.payment_id]
    return data


def base(**changes):
    """A clean payment with enough history for every check."""
    data = AssessmentInput(
        payment=payment(), invoice=invoice(),
        supplier=SupplierData("S1", "Demo", "US", "USD", ACC),
        invoice_history=tuple(
            InvoiceRecord(f"I{i}", "S1", f"N{i}", D(900 + i), "USD", date(2026, 1, i + 1))
            for i in range(5)),
        payment_history=tuple(
            payment(f"P{i}", f"I{i}", str(900 + i), i + 1) for i in range(5)),
        documents=DOCS)
    fields = {"payment": data.payment, "supplier": data.supplier, **changes}
    reconciled(fields)
    return replace(data, **fields)


def codes(result):
    return {f.code for f in result.factors}


def test_clean_payment_is_low_and_reproducible():
    first = evaluate(base())
    assert (first.risk_score, first.risk_level, first.factors) == (0, RiskLevel.LOW, ())
    assert evaluate(base()) == first


@pytest.mark.parametrize("changes, code, score", [
    ({"documents": ("invoice",)}, "MISSING_DOCUMENTS", 30),
    ({"invoice": invoice(number="N1")}, "DUPLICATE_INVOICE", 60),
    ({"invoice": invoice(currency="EUR")}, "CURRENCY_MISMATCH", 40),
    ({"invoice": invoice(amount="900.5", day=19)}, "OVERPAYMENT", 40),
    ({"invoice": invoice(amount="1200")}, "UNDERPAYMENT", 15),
    ({"invoice": invoice(supplier="S2")}, "SUPPLIER_ID_MISMATCH", None),
    ({"invoice": None}, "INVOICE_NOT_FOUND", 40),
    ({"supplier": None}, "SUPPLIER_UNKNOWN", 30),
    ({"other_supplier_accounts": (ACC,)}, "ACCOUNT_SHARED_BY_SUPPLIERS", 40),
])
def test_single_factors(changes, code, score):
    result = evaluate(base(**changes))
    assert code in codes(result)
    if score is not None:
        assert result.risk_score == score


def test_changed_account_counts_once_per_group():
    result = evaluate(base(payment=payment(beneficiary_account="DEMO-US-99998888")))
    assert {"BENEFICIARY_CHANGED", "ACCOUNT_NOT_PREVIOUSLY_PAID"} <= codes(result)
    assert result.risk_score == 60
    assert sorted(f.points for f in result.factors) == [0, 60]
    assert "DEMO-US-99998888" not in repr(result)


def test_multiple_factors_reach_critical():
    result = evaluate(base(payment=payment(beneficiary_account="DEMO-US-99998888",
                                           amount="9000"),
                           invoice=invoice(amount="9000")))
    assert result.risk_score == 90 and result.risk_level == RiskLevel.CRITICAL
    assert result.recommendation == "MANUAL_REVIEW_BEFORE_PAYMENT"


def test_repeated_amount_multiple_payments_and_duplicate_reference():
    history = base().invoice_history + (invoice("I8", "OTHER", day=1),)
    assert "REPEATED_AMOUNT" in codes(evaluate(base(invoice_history=history)))
    again = base().payment_history + (payment("P8", "I9", day=18, reference="ref-p9"),)
    result = evaluate(base(payment_history=again))
    assert {"MULTIPLE_PAYMENTS_FOR_INVOICE", "DUPLICATE_PAYMENT_REFERENCE"} <= codes(result)
    assert result.risk_score == 60
    failed = base().payment_history + (
        payment("P8", "I9", day=18, status="failed"),)
    assert evaluate(base(payment_history=failed)).risk_score == 0


def test_conflicting_invoice_id_frequency_and_new_country():
    clash = base().invoice_history + (invoice(amount="5"),)
    assert "CONFLICTING_INVOICE_ID" in codes(evaluate(base(invoice_history=clash)))
    burst = base().payment_history + tuple(
        payment(f"B{i}", f"X{i}", day=20, sent_at=datetime(2026, 6, 20, 9)) for i in range(3))
    assert "HIGH_PAYMENT_FREQUENCY" in codes(evaluate(base(payment_history=burst)))
    settings = EngineSettings(new_country_min_history=1)
    result = evaluate(base(paid_countries=("DE",)), settings)
    assert "NEW_COUNTRY" in codes(result)


def test_little_history_is_not_evidence():
    result = evaluate(base(payment_history=(), invoice_history=()))
    assert codes(result) == {"SUPPLIER_NEW"} and result.risk_level == RiskLevel.LOW
    assert set(result.insufficient_history) == {"duplicate_invoice", "amount"}
    assert result.data_confidence == "LOW" and "amount" in result.checks_not_run


def test_history_gap_floor_can_be_switched_on():
    result = evaluate(base(payment_history=(), invoice_history=()),
                      EngineSettings(history_gaps_raise_score=True))
    assert result.risk_level == RiskLevel.MEDIUM


def test_real_evidence_still_counts_without_history():
    changed = payment(beneficiary_account="DEMO-US-99998888")
    result = evaluate(base(payment=changed, payment_history=(), invoice_history=()))
    assert result.risk_level == RiskLevel.HIGH and result.data_confidence == "LOW"


def test_confidence_high_when_everything_key_ran():
    assert evaluate(base()).data_confidence == "HIGH"


def test_missing_data_is_not_negative_evidence_and_not_safe():
    result = evaluate(AssessmentInput(payment=payment(beneficiary_account=None),
                                      invoice=invoice(),
                                      supplier=SupplierData("S1")))
    assert result.factors == () and result.risk_score == 30
    assert {"duplicate_invoice", "amount", "beneficiary"} <= set(result.checks_not_run)
    relaxed = evaluate(base(documents=None))
    assert relaxed.risk_score == 0 and relaxed.checks_not_run == ("documents",)
    assert evaluate(base(payment_history=None, invoice_history=None),
                    EngineSettings(floor_checks=frozenset())).risk_score == 0


def test_payment_history_outage_is_never_low():
    result = evaluate(base(payment_history=None))
    assert result.risk_score == 30 and "duplicate_payment" in result.checks_not_run


def line(lid="L1", amount="83000", reference="REFP9", day=20, **extra):
    return BankLine(lid, date(2026, 6, day), D(amount), reference, **extra)


@pytest.mark.parametrize("lines, status, code", [
    ((line(),), "credited", None),
    # Backend C's tolerance (the larger of INR 1 or 0.1%) is authoritative;
    # B's former 0.25% would have accepted the second of these.
    ((line(amount="83083"),), "credited", None),
    ((line(amount="83200"),), "credited", "BANK_AMOUNT_MISMATCH"),
    ((line(amount="90000"),), "credited", "BANK_AMOUNT_MISMATCH"),
    ((line(), line("L2")), "credited", "BANK_DUPLICATE_REFERENCE"),
    ((line(currency="USD"),), "credited", "BANK_CURRENCY_MISMATCH"),
    ((line(reference=""),), "credited", "BANK_POSSIBLE_MATCH"),
    ((line(reference="ZZZ", amount="5"),), "credited", "BANK_UNMATCHED"),
    ((line(reference="ZZZ", amount="5"),), "processing", None),
    ((line(reference="ZZZ", amount="5", day=1),), "credited", None),
    ((), "credited", None),
])
def test_bank_signals(lines, status, code):
    result = evaluate(base(payment=payment(status=status), bank_lines=lines))
    assert codes(result) == ({code} if code else set())


def test_model_flag_never_adds_on_top_of_rules():
    assert evaluate(base(anomaly_flag=True)).risk_score == 30
    both = evaluate(base(anomaly_flag=True, documents=("invoice",)))
    assert both.risk_score == 30
    assert [f.points for f in both.factors if f.code == "MODEL_REVIEW_FLAG"] == [0]


def test_weights_and_thresholds_are_configurable():
    settings = EngineSettings(weights={"MISSING_DOCUMENTS": 85})
    result = evaluate(base(documents=()), settings)
    assert result.risk_level == RiskLevel.CRITICAL


def test_unmatched_bank_lines_are_listed():
    lines = (line(), line("L2", reference="SALARY1"), line("L3", reference=""))
    found = unmatched_bank_lines(lines, (payment(),))
    assert [item.line_id for item in found] == ["L2", "L3"]
    assert unmatched_bank_lines((), ()) == ()


@pytest.mark.parametrize("bad", [
    {"weights": {"NOPE": 1}}, {"weights": {"MISSING_DOCUMENTS": 101}},
    {"frequency_limit": 0}, {"bank_amount_tolerance": 0.1},
    {"floor_checks": frozenset({"documents"})},
])
def test_bad_settings(bad):
    with pytest.raises(ValueError):
        EngineSettings(**bad)


@pytest.mark.parametrize("bad", [
    {"payment_id": ""}, {"invoice_id": None}, {"supplier_id": " "},
    {"amount": D("-1")}, {"amount": 5.0}, {"currency": "usd"},
    {"total_debit_inr": D("NaN")}, {"sent_at": "2026-01-01"},
])
def test_invalid_payment_rejected(bad):
    with pytest.raises(ValueError):
        replace(payment(), **bad)


def test_mismatched_records_rejected():
    for changes in ({"invoice": invoice("OTHER")}, {"supplier": SupplierData("S2")}):
        with pytest.raises(ValueError):
            evaluate(base(**changes))


# --- repeated amounts ------------------------------------------------------

def old_invoice(iid, month):
    return InvoiceRecord(iid, "S1", "OTHER-" + iid, D("1000"), "USD", date(2026, month, 1))


def test_repeat_months_apart_is_flagged_once_but_not_a_regular_charge():
    one = base().invoice_history + (old_invoice("R1", 2),)
    assert "REPEATED_AMOUNT" in codes(evaluate(base(invoice_history=one)))
    regular = one + (old_invoice("R2", 3),)
    assert "REPEATED_AMOUNT" not in codes(evaluate(base(invoice_history=regular)))


# --- fees ------------------------------------------------------------------

def fee_payment(pid, iid, fee, amount="1000", day=1, provider="BANK"):
    return payment(pid, iid, amount, day, provider_id=provider,
                   mid_market_rate=D("80"), fees_incl_gst_inr=D(fee))


def fee_case(fee, **history):
    past = tuple(fee_payment(f"P{i}", f"I{i}", "800", str(1000 + i), i + 1, **history)
                 for i in range(5))
    return evaluate(base(payment=fee_payment("P9", "I9", fee, day=20),
                         payment_history=past))


@pytest.mark.parametrize("fee, flagged", [("1900", False), ("3600", True)])
def test_fee_outlier(fee, flagged):
    assert ("FEE_OUTLIER" in codes(fee_case(fee))) is flagged


def test_fee_is_only_compared_with_the_same_provider():
    result = fee_case("3600", provider="PROV_A")
    assert "FEE_OUTLIER" not in codes(result)
    assert any("Fee not compared" in w for w in result.warnings)


# --- settlement ------------------------------------------------------------

def settled(pid, iid, days):
    sent = date(2026, 5, 1)
    return payment(pid, iid, status="credited", sent_at=datetime(2026, 5, 1, 10),
                   credited_date=sent + timedelta(days=days), provider_id="BANK")


def settlement_case(as_of=date(2026, 7, 30), **changes):
    fields = dict(provider_id="BANK", sent_at=datetime(2026, 6, 20, 10))
    past = tuple(settled(f"H{i}", f"J{i}", 3) for i in range(20))
    return evaluate(base(payment=payment(**{**fields, **changes}),
                         payment_history=past, as_of=as_of))


@pytest.mark.parametrize("changes, flagged", [
    ({"status": "credited", "credited_date": date(2026, 6, 26)}, False),
    ({"status": "credited", "credited_date": date(2026, 7, 2)}, True),
    ({"status": "processing"}, True),
    ({"status": "failed"}, False),
    ({"status": "credited"}, False),
])
def test_settlement_overdue(changes, flagged):
    assert ("SETTLEMENT_OVERDUE" in codes(settlement_case(**changes))) is flagged


def test_settlement_uses_only_what_is_known_on_the_day():
    late = {"status": "credited", "credited_date": date(2026, 7, 2)}
    assert "SETTLEMENT_OVERDUE" not in codes(settlement_case(date(2026, 6, 23), **late))
    assert "SETTLEMENT_OVERDUE" not in codes(settlement_case(None, status="processing"))


# --- bank reference mismatch -----------------------------------------------

def mismatch(lines, known=frozenset({"REFP9", "REFOTHER"})):
    return evaluate(base(payment=payment(status="credited"), bank_lines=lines,
                         known_references=known))


def test_single_unclaimed_line_with_wrong_reference_is_flagged():
    result = mismatch((line(reference="UNRELATED-1"),))
    assert codes(result) == {"BANK_REFERENCE_MISMATCH"} and result.risk_score == 30


@pytest.mark.parametrize("lines, known, code", [
    ((line(reference="UNRELATED-1"), line("L2", reference="UNRELATED-2")),
     frozenset({"REFP9"}), "BANK_POSSIBLE_MATCH"),
    ((line(reference="REFOTHER"),), frozenset({"REFP9", "REFOTHER"}), "BANK_UNMATCHED"),
    # C always reconciles against every payment, so this reference is on none.
    ((line(reference="UNRELATED-1"),), None, "BANK_REFERENCE_MISMATCH"),
])
def test_ambiguous_or_claimed_lines_are_not_called_mismatches(lines, known, code):
    assert codes(mismatch(lines, known)) == {code}


@pytest.mark.parametrize("bad", [
    {"fee_multiplier": D("1")}, {"fee_size_band": 2}, {"settlement_min_history": 0},
    {"history_gaps_raise_score": "yes"},
])
def test_bad_new_settings(bad):
    with pytest.raises(ValueError):
        EngineSettings(**bad)


def lifecycle(status, **changes):
    """A payment sent long enough ago to be overdue if it has not settled."""
    past = tuple(
        payment(f"P{i}", f"I{i}", "1000", 1, status="credited", provider_id="BANK",
                credited_date=date(2026, 6, 3))
        for i in range(100, 120))
    return evaluate(base(
        payment=payment(day=1, status=status, provider_id="BANK"),
        payment_history=past, as_of=date(2026, 6, 30), **changes))


@pytest.mark.parametrize("status", ["credited", "completed", "COMPLETED"])
def test_settled_without_credit_date_is_not_overdue(status):
    assert "SETTLEMENT_OVERDUE" not in codes(lifecycle(status))


def test_completed_with_a_late_credit_date_is_still_flagged():
    result = evaluate(base(
        payment=payment(day=1, status="COMPLETED", provider_id="BANK",
                        credited_date=date(2026, 6, 25)),
        payment_history=tuple(
            payment(f"P{i}", f"I{i}", "1000", 1, provider_id="BANK",
                    credited_date=date(2026, 6, 3)) for i in range(100, 120)),
        as_of=date(2026, 6, 30)))
    assert "SETTLEMENT_OVERDUE" in codes(result)


@pytest.mark.parametrize("status", ["CREATED", "INITIATED", "PROCESSING"])
def test_unsettled_statuses_can_still_be_overdue(status):
    assert "SETTLEMENT_OVERDUE" in codes(lifecycle(status))


def test_failed_is_not_overdue():
    assert "SETTLEMENT_OVERDUE" not in codes(lifecycle("FAILED"))


def test_returned_is_not_overdue():
    """A returned payment is not awaiting settlement and must not be late."""
    assert "SETTLEMENT_OVERDUE" not in codes(lifecycle("RETURNED"))


def test_completed_without_a_bank_line_is_reported_like_credited():
    lines = (line(reference="ZZZ", amount="5"),)
    result = evaluate(base(payment=payment(status="COMPLETED"), bank_lines=lines))
    assert codes(result) == {"BANK_UNMATCHED"}


DUPLICATE_CODES = {"MULTIPLE_PAYMENTS_FOR_INVOICE", "DUPLICATE_PAYMENT_REFERENCE"}


@pytest.mark.parametrize("status, flagged", [
    ("RETURNED", False), ("returned", False), ("FAILED", False),
    ("CREATED", True), ("INITIATED", True), ("PROCESSING", True), ("COMPLETED", True),
])
def test_retry_is_a_duplicate_only_while_the_earlier_payment_is_live(status, flagged):
    earlier = payment("P1", "I9", day=10, status=status, reference="REFP9")
    result = evaluate(base(payment_history=base().payment_history + (earlier,)))
    assert codes(result) & DUPLICATE_CODES == (DUPLICATE_CODES if flagged else set())
