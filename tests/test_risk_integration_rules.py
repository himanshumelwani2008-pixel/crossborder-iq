"""Rules for consuming Backend C: nothing unconfirmed may look clean."""

import http.client
import json
from datetime import date
from decimal import Decimal as D

import pytest

from backend.risk_bank import from_view
from backend.risk_engine import evaluate
from backend.risk_sources import (
    HttpPaymentService, HttpReconciliationSource, InvalidPaymentResponse,
    PaymentServiceUnavailable,
)
from tests.test_risk_engine import base, codes, payment

TODAY = date(2026, 6, 30)


def view(**groups):
    return {"run_id": "R1", "rules_version": "c-1", "statement_from": "2026-06-01",
            "statement_to": "2026-06-30", "confirmed": [], "unmatched": [],
            "candidates": [], **groups}


def item(result, method="x", problems=(), pid="P9"):
    return {"result": result, "method": method, "payment_id": pid,
            "candidate_payment_ids": [pid], "problems": [{"code": c} for c in problems]}


def assess(status, rec=None, as_of=TODAY):
    return evaluate(base(payment=payment(status=status), as_of=as_of,
                         reconciliation=None if rec is None else from_view(rec, "P9")))


@pytest.mark.parametrize("status", ["completed", "COMPLETED", "credited"])
def test_settled_but_unreconciled_is_not_low(status):
    result = assess(status)
    assert "reconciliation" in result.checks_not_run
    assert (result.risk_score, result.risk_level.value, result.data_confidence) == (30, "MEDIUM", "LOW")


def test_unsettled_and_unreconciled_is_not_run_but_not_raised():
    result = assess("processing")
    assert "reconciliation" in result.checks_not_run
    assert result.data_confidence == "MEDIUM" and result.risk_score < 30


def test_pre_payment_does_not_expect_reconciliation():
    assert "reconciliation" not in assess("created", as_of=None).checks_not_run


def test_confirmed_match_completes_the_check():
    result = assess("completed", view(confirmed=[item("matched")]))
    assert "reconciliation" not in result.checks_not_run and not codes(result)


@pytest.mark.parametrize("problem", ["STATUS_NOT_ELIGIBLE", "DATE_OUT_OF_WINDOW", "DATE_INVALID"])
def test_needs_review_stays_a_review(problem):
    rec = view(candidates=[item("needs_review", "reference_conflict", [problem])])
    result = assess("failed", rec)
    assert "reconciliation" in result.checks_not_run
    assert result.risk_score == 30 and result.recommendation.value == "REVIEW_REQUIRED"


@pytest.mark.parametrize("rec", [
    view(confirmed=[item("needs_review")]),
    view(confirmed=[item("matched", pid="OTHER")]),
    view(candidates=[item("needs_review", pid="OTHER")]),
    view(unmatched=[item("matched")]),
])
def test_results_that_do_not_fit_are_rejected(rec):
    with pytest.raises(ValueError):
        from_view(rec, "P9")


def source(body):
    return HttpReconciliationSource("http://c", fetch=lambda u, t: (200, json.dumps(body).encode()))


@pytest.mark.parametrize("body", [
    {"payment_id": "OTHER", "reconciliation": None}, {"reconciliation": None}, [],
    {"payment_id": "P9", "reconciliation": view(confirmed=[item("matched", pid="OTHER")])},
])
def test_bad_reconciliation_response(body):
    with pytest.raises(InvalidPaymentResponse):
        source(body).get("P9")


def test_truncated_response_is_unavailable():
    def broken(url, timeout):
        raise http.client.IncompleteRead(b"")

    with pytest.raises(PaymentServiceUnavailable):
        HttpPaymentService("http://c", fetch=broken).get_payment("P9")


def test_payment_without_identity_says_why():
    row = {"payment_id": "1", "status": "CREATED"}
    service = HttpPaymentService("http://c", fetch=lambda u, t: (200, json.dumps(row).encode()))
    with pytest.raises(ValueError, match="cannot be assessed"):
        service.get_payment("1")


def fees(**mine):
    past = tuple(payment(f"P{i}", f"I{i}", "1000", 1, provider_id="B",
                         mid_market_rate=D("83"), fees_incl_gst_inr=D("100")) for i in range(5))
    target = payment(provider_id="B", mid_market_rate=D("83"), fees_incl_gst_inr=D("5000"), **mine)
    return evaluate(base(payment=target, payment_history=past))


def test_unconfirmed_pricing_never_raises_a_fee_flag():
    assert "FEE_OUTLIER" in codes(fees())
    assert "FEE_OUTLIER" not in codes(fees(pricing_approval="project_supported_unconfirmed"))
