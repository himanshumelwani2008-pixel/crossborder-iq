"""Automatic checks for bank statement reconciliation."""

from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services import payment_store
from app.services.reconciliation import PaymentRecord, Settings, name_score, reconcile

client = TestClient(app)


@pytest.fixture(autouse=True)
def fresh_payments():
    payment_store.reset()


PAY = PaymentRecord(1, "PROCESSING", "REF1", "Elbe Optik GmbH",
                    Decimal("100000.00"), date(2026, 12, 1))


def line(line_id="L1", amount="100000.00", day="2026-12-02", ref="REF1",
         description="OUTWARD REMITTANCE ELBE OPTIK GMBH"):
    return {"bank_line_id": line_id, "debit_inr": amount, "value_date": day,
            "reference": ref, "description": description}


def kinds(results):
    return [r["result"] for r in results]


def test_exact_match_explains_itself():
    [r] = reconcile([PAY], [line()])
    assert (r["result"], r["payment_id"], r["method"]) == ("matched", 1, "exact_reference")
    assert "Reference is identical" in r["explanation"]
    assert "equals the estimate" in r["explanation"]


def test_reference_ignores_case_and_punctuation():
    assert kinds(reconcile([PAY], [line(ref="ref-1")])) == ["matched"]


@pytest.mark.parametrize("amount, expected", [
    ("100100.00", "matched"),       # exactly 0.1%
    ("99900.00", "matched"),
    ("100100.01", "needs_review"),
    ("103000.00", "needs_review"),
])
def test_amount_tolerance(amount, expected):
    [r] = reconcile([PAY], [line(amount=amount)])
    assert r["result"] == expected
    assert r["amount_difference_inr"] == Decimal(amount) - Decimal("100000.00")


def test_amount_mismatch_explanation():
    [r] = reconcile([PAY], [line(amount="103000")])
    assert "differs from the estimated outlay by Rs 3000.00" in r["explanation"]


@pytest.mark.parametrize("day, expected", [
    ("2026-12-01", "matched"), ("2026-12-06", "matched"),
    ("2026-12-07", "needs_review"), ("2026-11-30", "needs_review"),
])
def test_date_window(day, expected):
    assert kinds(reconcile([PAY], [line(day=day)])) == [expected]


@pytest.mark.parametrize("field, value, words", [
    ("day", "2026-13-40", "value date is invalid"),
    ("day", "01/12/2026", "value date is invalid"),
    ("day", None, "value date is missing"),
    ("amount", None, "amount is missing"),
    ("amount", "  ", "amount is missing"),
    ("amount", "abc", "not a number"),
    ("amount", True, "not a number"),
    ("amount", "NaN", "not a valid positive debit"),
    ("amount", "Infinity", "not a valid positive debit"),
    ("amount", "-5", "not a valid positive debit"),
    ("amount", "0", "not a valid positive debit"),
])
def test_invalid_data_is_never_matched(field, value, words):
    [r] = reconcile([PAY], [line(**{field: value})])
    assert r["result"] == "needs_review"
    assert words in r["explanation"]
    assert r["candidate_payment_ids"] == [1]


def test_payment_with_no_expected_amount():
    [r] = reconcile([replace(PAY, expected_debit_inr=None)], [line()])
    assert r["result"] == "needs_review"


def test_bank_line_with_no_payment():
    results = reconcile([], [line()])
    assert kinds(results) == ["unmatched_bank_transaction"]


def test_payment_with_no_bank_line():
    [r] = reconcile([PAY], [])
    assert (r["result"], r["payment_id"]) == ("unmatched_payment", 1)


@pytest.mark.parametrize("status", ["CREATED", "FAILED"])
def test_no_debit_expected(status):
    assert reconcile([replace(PAY, status=status)], []) == []


@pytest.mark.parametrize("status", ["CREATED", "FAILED", "RETURNED"])
def test_status_blocks_automatic_match(status):
    [r] = reconcile([replace(PAY, status=status)], [line()])
    assert r["result"] == "needs_review"
    assert status in r["explanation"]


def test_duplicate_reference_on_bank_lines():
    results = reconcile([PAY], [line("L1"), line("L2")])
    assert kinds(results) == ["needs_review", "needs_review"]


def test_duplicate_reference_on_payments():
    results = reconcile([PAY, replace(PAY, payment_id=2)], [line()])
    assert kinds(results) == ["needs_review"]
    assert results[0]["candidate_payment_ids"] == [1, 2]


def test_duplicate_bank_line_id():
    results = reconcile([PAY], [line(ref=None), line(ref=None)])
    assert "matched" not in kinds(results)


def test_no_reference_is_only_a_suggestion_by_default():
    [r] = reconcile([PAY], [line(ref=None)])
    assert (r["result"], r["method"], r["payment_id"]) == ("needs_review", "suggestion", None)
    assert r["candidate_payment_ids"] == [1]


AUTO = Settings(auto_match_without_reference=True)


def test_no_reference_can_match_when_switched_on():
    [r] = reconcile([PAY], [line(ref=None)], AUTO)
    assert (r["result"], r["method"]) == ("matched", "amount_date_name")


def test_ambiguous_two_payments():
    two = [PAY, replace(PAY, payment_id=2, reference="REF2")]
    [r] = reconcile(two, [line(ref=None)], AUTO)
    assert (r["result"], r["method"]) == ("needs_review", "ambiguous")
    assert r["candidate_payment_ids"] == [1, 2]


def test_one_to_one_two_lines_one_payment():
    results = reconcile([PAY], [line("L1", ref=None), line("L2", ref=None)], AUTO)
    assert kinds(results) == ["needs_review", "needs_review"]


def test_payment_used_by_reference_is_not_reused():
    results = reconcile([PAY], [line("L1"), line("L2", ref=None)], AUTO)
    assert kinds(results) == ["matched", "unmatched_bank_transaction"]


def test_payment_under_review_is_not_auto_matched_by_another_line():
    results = reconcile([PAY], [line("L1", amount="103000"), line("L2", ref=None)], AUTO)
    assert kinds(results) == ["needs_review", "needs_review"]


def test_order_does_not_change_the_outcome():
    bank = [line("L1", ref=None), line("L2"), line("L3", ref="ZZZ")]
    outcome = lambda rows: sorted((r["bank_line_id"], r["result"]) for r in reconcile([PAY], rows))
    assert outcome(bank) == outcome(bank[::-1])


def test_unknown_reference_is_never_auto_matched():
    [r] = reconcile([PAY], [line(ref="WRONG")], AUTO)
    assert r["result"] == "needs_review"
    assert "not on any payment" in r["explanation"]


def test_different_supplier_is_not_suggested():
    [first, second] = reconcile([PAY], [line(ref=None, description="OFFICE RENT DECEMBER")])
    assert first["result"] == "unmatched_bank_transaction"
    assert second["result"] == "unmatched_payment"


def test_numbered_names_are_different_suppliers():
    assert name_score("Synthetic Supplier 0057", "Synthetic Supplier 0058") == 0
    assert name_score("Synthetic Supplier 0057", "OUTWARD REMITTANCE Synthetic Supplier 0057") == 100


# ---- The endpoint, using the three TEMPORARY mock payments ----

def post(*rows):
    return client.post("/reconcile", json={"transactions": list(rows)})


def test_endpoint_uses_tracked_status_and_date():
    body = post(line(ref="MOCK-REF-2", amount="250000.00")).json()
    assert body["is_mock"] is True
    assert body["summary"] == {"matched": 1, "needs_review": 0,
                               "unmatched_payment": 1, "unmatched_bank_transaction": 0}
    assert body["results"][0]["payment_id"] == 2


def test_endpoint_follows_a_status_change():
    client.post("/payments/2/status", json={"status": "RETURNED", "reason": "test"})
    body = post(line(ref="MOCK-REF-2", amount="250000.00")).json()
    assert body["results"][0]["result"] == "needs_review"


def test_endpoint_does_not_change_payments():
    before = client.get("/payments/2/status").json()
    post(line(ref="MOCK-REF-2", amount="250000.00"))
    assert client.get("/payments/2/status").json() == before


def test_endpoint_keeps_bad_rows_visible():
    response = post({"bank_line_id": "X"})
    assert response.status_code == 200
    assert response.json()["results"][0]["method"] == "invalid_data"


def test_endpoint_accepts_nan_without_crashing():
    raw = '{"transactions":[{"bank_line_id":"N","value_date":"2026-12-02","debit_inr":NaN}]}'
    response = client.post("/reconcile", content=raw, headers={"Content-Type": "application/json"})
    assert response.status_code == 200
    assert response.json()["results"][0]["result"] == "needs_review"


@pytest.mark.parametrize("body", [{}, {"transactions": "x"}, {"transactions": [{}]}])
def test_endpoint_rejects_a_malformed_request(body):
    assert client.post("/reconcile", json=body).status_code == 422


def test_hyphenated_reference_is_not_part_of_the_supplier_name():
    from app.services.reconciliation import name_score
    assert name_score("Invented Supplier 0035",
                      "OUTWARD REMITTANCE Invented Supplier 0035 UNRELATED-0000086",
                      "UNRELATED-0000086") == 100
    assert name_score("Invented Supplier 0035",
                      "OUTWARD REMITTANCE Invented Supplier 0036 UNRELATED-0000086",
                      "UNRELATED-0000086") == 0
