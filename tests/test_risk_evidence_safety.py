"""Missing, invalid or foreign reconciliation evidence is never clean. Synthetic data."""

import json

import pytest

from backend.risk_history import InMemoryAssessmentRepository
from backend.risk_service import RiskService
from backend.risk_sources import (
    HttpReconciliationSource, InMemoryPaymentService, InMemoryReferenceData,
)
from tests.test_risk_engine import payment


def service(body):
    source = HttpReconciliationSource("http://c", fetch=lambda u, t: (200, json.dumps(body).encode()))
    return RiskService(
        InMemoryPaymentService([payment(status="completed")]), InMemoryReferenceData(),
        InMemoryAssessmentRepository(), reconciliation=source)


OTHERS_MATCH = {
    "run_id": "R", "rules_version": "c", "statement_from": None, "statement_to": None,
    "unmatched": [], "candidates": [], "confirmed": [
        {"result": "matched", "method": "exact_reference", "payment_id": "P1", "problems": []}]}


@pytest.mark.parametrize("body", [
    {"payment_id": "P9", "reconciliation": None},              # missing
    {"payment_id": "P9", "reconciliation": {"run_id": "R"}},   # invalid
    {"payment_id": "P1", "reconciliation": OTHERS_MATCH},      # another payment's answer
    {"payment_id": "P9", "reconciliation": OTHERS_MATCH},      # another payment's match
])
def test_evidence_that_is_not_ours_or_not_there_is_never_clean(body):
    record = service(body).assess("P9")
    assert "reconciliation" in record.checks_not_run
    assert record.risk_score >= 30 and record.assessment_status == "INCOMPLETE"
