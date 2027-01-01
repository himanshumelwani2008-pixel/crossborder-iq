"""The 0.25% amount tolerance must not hide anything else. Synthetic data.

Bank results come from Backend C's real rules. Expected debit is INR 83,000,
so 0.25% is exactly INR 207.50.
"""

from datetime import date
from decimal import Decimal as D

import pytest

from backend.risk_bank import Reconciliation, reconcile_locally
from backend.risk_engine import FACTORS, EngineSettings, evaluate
from backend.risk_records import BankLine
from tests.test_risk_engine import base, codes, payment

LATE = {"day": 30}
FAILED = {"status": "failed"}


def assess(gap, day=20, status="completed"):
    """Sent 20 June. ``gap`` is bank debit minus expected, in INR."""
    target = payment(status=status)
    line = BankLine("L1", date(2026, 6, day), D("83000") + D(gap), target.reference)
    rec = reconcile_locally((target,), (line,), {"S1": "Demo"})[target.payment_id]
    return evaluate(base(payment=target, reconciliation=rec, as_of=date(2026, 6, 30)))


def warned(result):
    return " ".join(result.warnings)


def summary(result):
    return result.risk_score, result.risk_level.value, result.recommendation.value


@pytest.mark.parametrize("gap", ["200.00", "-200.00"])
def test_small_gap_alone_is_clean_but_recorded(gap):
    result = assess(gap)
    assert codes(result) == set() and result.risk_score == 0
    assert "AMOUNT_MISMATCH" in warned(result)
    assert "reconciliation" not in result.checks_not_run


@pytest.mark.parametrize("gap", ["200.00", "-200.00"])
@pytest.mark.parametrize("extra, problems", [
    (LATE, ["DATE_OUT_OF_WINDOW"]),
    (FAILED, ["STATUS_NOT_ELIGIBLE"]),
    ({**LATE, **FAILED}, ["DATE_OUT_OF_WINDOW", "STATUS_NOT_ELIGIBLE"]),
])
def test_small_gap_never_hides_another_problem(gap, extra, problems):
    result = assess(gap, **extra)
    assert "BANK_AMOUNT_MISMATCH" not in codes(result)
    for code in [*problems, "AMOUNT_MISMATCH"]:
        assert code in warned(result)
    assert summary(result) == (30, "MEDIUM", "REVIEW_REQUIRED")
    assert "reconciliation" in result.checks_not_run and result.data_confidence == "LOW"


@pytest.mark.parametrize("gap", ["207.50", "-207.50"])
def test_exactly_the_threshold_is_not_scored(gap):
    assert "BANK_AMOUNT_MISMATCH" not in codes(assess(gap))


@pytest.mark.parametrize("gap", ["207.51", "-207.51", "7000.00", "-7000.00"])
def test_above_the_threshold_is_scored(gap):
    result = assess(gap)
    assert "BANK_AMOUNT_MISMATCH" in codes(result)
    assert summary(result) == (40, "MEDIUM", "REVIEW_REQUIRED")


def test_codes_stay_visible_above_the_threshold_too():
    result = assess("7000.00", **LATE, **FAILED)
    for code in ("STATUS_NOT_ELIGIBLE", "AMOUNT_MISMATCH", "DATE_OUT_OF_WINDOW"):
        assert code in warned(result)


def test_a_small_gap_does_not_hide_another_bank_line():
    def item(codes_, method, line_id):
        return {"result": "needs_review", "method": method, "bank_line_id": line_id,
                "candidate_payment_ids": ["P9"], "amount_difference_inr": "200.00",
                "payment_id": None, "problems": [{"code": c} for c in codes_]}
    rec = Reconciliation("R", "c", date(2026, 6, 1), date(2026, 6, 30), candidates=(
        item(["AMOUNT_MISMATCH"], "reference_conflict", "L1"),
        item(["REFERENCE_DUPLICATE"], "duplicate_reference", "L2")))
    result = evaluate(base(reconciliation=rec, as_of=date(2026, 6, 30)))
    assert codes(result) == {"BANK_DUPLICATE_REFERENCE"}
    assert "REFERENCE_DUPLICATE" in warned(result)


@pytest.mark.parametrize("gap", [None, "", "abc", "NaN", "sNaN", "Infinity"])
def test_an_unreadable_gap_is_scored_not_ignored(gap):
    item = {"result": "needs_review", "method": "reference_conflict", "bank_line_id": "L1",
            "candidate_payment_ids": ["P9"], "amount_difference_inr": gap, "payment_id": None,
            "problems": [{"code": "AMOUNT_MISMATCH"}]}
    rec = Reconciliation("R", "c", None, None, candidates=(item,))
    assert "BANK_AMOUNT_MISMATCH" in codes(evaluate(base(reconciliation=rec)))


def test_threshold_and_weight_are_unchanged():
    assert EngineSettings().bank_amount_tolerance == D("0.0025")
    assert FACTORS["BANK_AMOUNT_MISMATCH"][2] == 40
