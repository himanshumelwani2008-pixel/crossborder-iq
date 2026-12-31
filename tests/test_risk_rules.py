"""Tests for the Backend B rule checks. All data is synthetic."""

from datetime import date, datetime
from decimal import Decimal

import pytest

from backend.risk_models import CheckName, CheckStatus, InvoiceRecord, RiskSettings
from backend.risk_rules import (
    check_beneficiary_change,
    check_duplicate_invoice,
    check_missing_documents,
    check_unusual_amount,
    run_all_checks,
)

ALL_DOCS = ["invoice", "purchase_order", "shipping_document"]
ACCOUNT = "GB29TEST0000001234"


def inv(invoice_id="new", supplier="S1", number="INV-100", amount="1000",
        currency="USD", day=date(2026, 6, 15)):
    return InvoiceRecord(invoice_id, supplier, number, Decimal(amount), currency, day)


def history(*amounts, currency="USD", supplier="S1"):
    return [
        inv(f"old{i}", supplier, f"OLD-{i}", a, currency, date(2026, 1, i + 1))
        for i, a in enumerate(amounts)
    ]


# --- documents ---

def test_all_documents_present_in_any_spelling():
    result = check_missing_documents(["Invoice", "Purchase Order", "shipping-document"])
    assert result.status == CheckStatus.CLEAR


def test_missing_documents_are_named():
    result = check_missing_documents(["invoice"])
    assert result.status == CheckStatus.FLAGGED
    assert "purchase_order, shipping_document" in result.explanation


@pytest.mark.parametrize("bad", ["invoice", None, [1], [""]])
def test_bad_documents_rejected(bad):
    with pytest.raises(ValueError):
        check_missing_documents(bad)


# --- duplicates ---

@pytest.mark.parametrize("number", ["INV-100", "inv 100", "INV/100"])
def test_same_number_is_duplicate(number):
    past = [inv("old", number="INV-100", amount="5")]
    result = check_duplicate_invoice(inv(number=number), past)
    assert result.status == CheckStatus.FLAGGED
    assert result.related_ids == ("old",)


def test_same_amount_and_date_under_new_number_is_flagged():
    result = check_duplicate_invoice(inv(), [inv("old", number="X-9")])
    assert result.status == CheckStatus.FLAGGED


def test_monthly_repeat_on_another_date_is_clear():
    past = [inv("old", number="INV-099", day=date(2026, 5, 15))]
    assert check_duplicate_invoice(inv(), past).status == CheckStatus.CLEAR


def test_other_supplier_and_itself_are_ignored():
    past = [inv("old", supplier="S2"), inv("new")]
    assert check_duplicate_invoice(inv(), past).status == CheckStatus.NOT_CHECKED


# --- beneficiary ---

def test_same_account_with_different_formatting_is_clear():
    result = check_beneficiary_change("gb29 test-0000 0012 34", ACCOUNT)
    assert result.status == CheckStatus.CLEAR


def test_changed_account_is_flagged_and_masked():
    result = check_beneficiary_change("GB29TEST0000009999", ACCOUNT)
    assert result.status == CheckStatus.FLAGGED
    assert "9999" in result.explanation and "1234" in result.explanation
    assert "GB29TEST" not in result.explanation


def test_no_verified_account_is_not_checked():
    assert check_beneficiary_change(ACCOUNT, None).status == CheckStatus.NOT_CHECKED


@pytest.mark.parametrize("bad", ["", "12", "abc$%^12345", None, "1" * 35])
def test_bad_account_rejected(bad):
    with pytest.raises(ValueError):
        check_beneficiary_change(bad, ACCOUNT)


# --- amount ---

@pytest.mark.parametrize(
    "amount, expected",
    [("3000", CheckStatus.CLEAR), ("3000.01", CheckStatus.FLAGGED)],
)
def test_amount_boundary(amount, expected):
    past = history("900", "1000", "1000", "1100", "50000")  # median 1000
    assert check_unusual_amount(inv(amount=amount), past).status == expected


def test_too_little_history_is_not_checked():
    result = check_unusual_amount(inv(amount="999999"), history("1", "2", "3", "4"))
    assert result.status == CheckStatus.NOT_CHECKED


def test_other_currencies_are_not_compared():
    past = history("1", "1", "1", "1", "1", currency="EUR")
    assert check_unusual_amount(inv(), past).status == CheckStatus.NOT_CHECKED


# --- validation and all checks together ---

@pytest.mark.parametrize(
    "changes",
    [
        {"amount": 1000.0}, {"amount": Decimal("0")}, {"amount": Decimal("-1")},
        {"amount": Decimal("NaN")}, {"currency": "usd"}, {"currency": "US"},
        {"invoice_number": "  "}, {"invoice_date": datetime(2026, 1, 1)},
    ],
)
def test_bad_invoice_rejected(changes):
    fields = dict(invoice_id="a", supplier_id="S1", invoice_number="1",
                  amount=Decimal("1"), currency="USD", invoice_date=date(2026, 1, 1))
    with pytest.raises(ValueError):
        InvoiceRecord(**{**fields, **changes})


@pytest.mark.parametrize(
    "changes",
    [{"large_amount_multiplier": Decimal("1")}, {"min_history_for_amount_check": 0}],
)
def test_bad_settings_rejected(changes):
    with pytest.raises(ValueError):
        RiskSettings(**changes)


def test_run_all_checks_returns_every_check():
    past = history("900", "1000", "1000", "1100", "1000")
    results = run_all_checks(inv(), past, ALL_DOCS, ACCOUNT, ACCOUNT)
    assert [r.check for r in results] == list(CheckName)
    assert all(r.status == CheckStatus.CLEAR for r in results)
