"""Acceptance tests for PROPOSED_B_minimal_fix_v2.patch. Synthetic data.

Copy to tests/ after applying v2. Bank results come from Backend C's real rules.
Expected debit is INR 83,000, so 0.25% is exactly INR 207.50.
"""

from datetime import date
from decimal import Decimal as D

import pytest

from backend.risk_bank import reconcile_locally
from backend.risk_engine import FACTORS, EngineSettings, evaluate
from backend.risk_records import BankLine
from tests.test_risk_engine import base, codes, payment


def assess(gap, day=20, status="completed"):
    """Payment sent 20 June. ``gap`` is bank debit minus expected, in INR."""
    target = payment(status=status)
    line = BankLine("L1", date(2026, 6, day), D("83000") + D(gap), target.reference)
    rec = reconcile_locally((target,), (line,), {"S1": "Demo"})[target.payment_id]
    return evaluate(base(payment=target, reconciliation=rec, as_of=date(2026, 6, 30)))


def warned(result):
    return " ".join(result.warnings)


@pytest.mark.parametrize("gap", ["200.00", "-200.00"])
def test_small_gap_alone_is_not_a_mismatch(gap):
    result = assess(gap)
    assert "BANK_AMOUNT_MISMATCH" not in codes(result)
    assert result.risk_score < 30
    assert "AMOUNT_MISMATCH" in warned(result)


@pytest.mark.parametrize("gap", ["200.00", "-200.00"])
@pytest.mark.parametrize("extra, problem", [
    ({"day": 30}, "DATE_OUT_OF_WINDOW"),
    ({"status": "failed"}, "STATUS_NOT_ELIGIBLE"),
])
def test_small_gap_never_hides_another_problem(gap, extra, problem):
    result = assess(gap, **extra)
    assert "BANK_AMOUNT_MISMATCH" not in codes(result)
    assert problem in warned(result) and "AMOUNT_MISMATCH" in warned(result)
    assert result.risk_score >= 30  # proposed: it still needs a person


@pytest.mark.parametrize("gap", ["207.50", "-207.50"])
def test_exactly_the_threshold_is_not_a_mismatch(gap):
    assert "BANK_AMOUNT_MISMATCH" not in codes(assess(gap))


@pytest.mark.parametrize("gap", ["207.51", "-207.51", "7000.00", "-7000.00"])
def test_above_the_threshold_is_a_mismatch(gap):
    result = assess(gap)
    assert "BANK_AMOUNT_MISMATCH" in codes(result) and result.risk_score >= 40


def test_settings_and_weight_are_unchanged():
    assert EngineSettings().bank_amount_tolerance == D("0.0025")
    assert FACTORS["BANK_AMOUNT_MISMATCH"][2] == 40
