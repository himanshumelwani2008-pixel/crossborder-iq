"""Tests for Backend B scoring (Module 2). All data is synthetic."""

from datetime import date
from decimal import Decimal

import pytest

from backend.risk_models import (
    CheckName,
    CheckResult,
    CheckStatus,
    InvoiceRecord,
    Recommendation,
    RiskLevel,
    ScoringSettings,
    Severity,
)
from backend.risk_rules import run_all_checks
from backend.risk_scoring import assess_risk, classify_score

C, F, N = CheckStatus.CLEAR, CheckStatus.FLAGGED, CheckStatus.NOT_CHECKED


def results(documents=C, duplicate=C, beneficiary=C, amount=C):
    statuses = (documents, duplicate, beneficiary, amount)
    return [
        CheckResult(name, status, f"{name} {status}", None if status == C else "Act")
        for name, status in zip(CheckName, statuses)
    ]


@pytest.mark.parametrize(
    "statuses, score, level",
    [
        ({}, 0, "LOW"),
        ({"documents": F}, 30, "MEDIUM"),
        ({"amount": F}, 30, "MEDIUM"),
        ({"duplicate": F}, 60, "HIGH"),
        ({"beneficiary": F}, 60, "HIGH"),
        ({"documents": F, "amount": F}, 60, "HIGH"),
        ({"documents": F, "duplicate": F, "beneficiary": F, "amount": F}, 100, "CRITICAL"),
        ({"documents": N, "duplicate": N, "beneficiary": N, "amount": N}, 30, "MEDIUM"),
        ({"amount": N}, 30, "MEDIUM"),
        ({"documents": F, "amount": N}, 30, "MEDIUM"),
        ({"beneficiary": F, "duplicate": N}, 60, "HIGH"),
    ],
)
def test_scores(statuses, score, level):
    assessment = assess_risk(results(**statuses))
    assert (assessment.risk_score, assessment.risk_level) == (score, level)


@pytest.mark.parametrize(
    "statuses, recommendation",
    [
        ({}, Recommendation.CONTINUE_STANDARD_CHECKS),
        ({"amount": F}, Recommendation.REVIEW_REQUIRED),
        ({"beneficiary": F}, Recommendation.MANUAL_REVIEW_BEFORE_PAYMENT),
    ],
)
def test_recommendations(statuses, recommendation):
    assert assess_risk(results(**statuses)).recommendation == recommendation


def test_mixed_results_keep_details_and_originals():
    given = results(documents=F, duplicate=C, beneficiary=N, amount=C)
    assessment = assess_risk(list(reversed(given)))
    assert assessment.check_results == tuple(given)
    flagged, unknown = assessment.detected_issues
    assert (flagged.check, flagged.status, flagged.severity, flagged.points) == (
        CheckName.MISSING_DOCUMENTS, F, Severity.MEDIUM, 30)
    assert (unknown.status, unknown.severity, unknown.points) == (N, Severity.UNKNOWN, 0)
    assert unknown.explanation and unknown.recommended_action
    assert "Could not check: beneficiary_change" in assessment.explanation


def test_clear_result_has_no_issues():
    assert assess_risk(results()).detected_issues == ()


@pytest.mark.parametrize(
    "score, level",
    [(0, "LOW"), (29, "LOW"), (30, "MEDIUM"), (59, "MEDIUM"), (60, "HIGH"), (79, "HIGH"), (80, "CRITICAL"), (100, "CRITICAL")],
)
def test_boundaries(score, level):
    assert classify_score(score) == RiskLevel(level)


@pytest.mark.parametrize("bad", [-1, 101, 30.0, True, None])
def test_bad_score_rejected(bad):
    with pytest.raises(ValueError):
        classify_score(bad)


def test_settings_are_configurable():
    custom = ScoringSettings(missing_documents_weight=45, high_threshold=40,
                             not_checked_minimum_score=35)
    assert assess_risk(results(documents=F), custom).risk_level == RiskLevel.HIGH
    assert assess_risk(results(amount=N), custom).risk_score == 35


@pytest.mark.parametrize(
    "changes",
    [
        {"beneficiary_change_weight": 0},
        {"duplicate_invoice_weight": 101},
        {"unusual_amount_weight": 30.5},
        {"missing_documents_weight": True},
        {"missing_documents_weight": 10},
        {"medium_threshold": 60},
        {"high_threshold": 20},
        {"critical_threshold": 60},
        {"not_checked_minimum_score": 10},
        {"not_checked_minimum_score": 60},
    ],
)
def test_invalid_configuration(changes):
    with pytest.raises(ValueError):
        ScoringSettings(**changes)


def test_incomplete_repeated_or_invalid_results_rejected():
    good = results()
    broken = CheckResult(CheckName.UNUSUAL_AMOUNT, "flagged", "x")
    for bad in ([], good[:3], good + good[:1], good[:3] + ["x"], good[:3] + [broken]):
        with pytest.raises(ValueError):
            assess_risk(bad)


def test_works_with_real_module_1_checks():
    invoice = InvoiceRecord("new", "S1", "INV-1", Decimal("100"), "USD", date(2026, 6, 1))
    old = InvoiceRecord("old", "S1", "inv 1", Decimal("100"), "USD", date(2026, 5, 1))
    checks = run_all_checks(
        invoice, [old], ["invoice", "purchase_order", "shipping_document"],
        "TEST00001111", "TEST00001111",
    )
    assessment = assess_risk(checks)
    assert assessment.risk_score == 60
    assert [i.check for i in assessment.detected_issues] == [
        CheckName.DUPLICATE_INVOICE, CheckName.UNUSUAL_AMOUNT]
