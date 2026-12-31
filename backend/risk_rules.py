"""Rule-based risk checks for CrossBorder IQ (Backend B, Module 1).

Four independent checks:

* missing mandatory documents;
* duplicate invoice;
* changed beneficiary bank account;
* unusually large amount compared with the supplier's history.

The checks only flag things for a person to review. They never prove fraud,
approve or block a payment, move money or call any service. They do not
calculate costs (that is ``backend.cost_engine``). Risk scoring is in
``backend.risk_scoring`` and ``backend.risk_engine``.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Sequence
from decimal import Decimal
from statistics import median
from typing import Optional

from backend.risk_models import (
    CheckName,
    CheckResult,
    CheckStatus,
    InvoiceRecord,
    RiskSettings,
)

__all__ = [
    "DEFAULT_SETTINGS",
    "check_missing_documents",
    "check_duplicate_invoice",
    "check_beneficiary_change",
    "check_unusual_amount",
    "run_all_checks",
]

DEFAULT_SETTINGS = RiskSettings()

# 34 characters is the longest possible IBAN.
_ACCOUNT = re.compile(r"[A-Z0-9]{5,34}")


def _document_key(name: object) -> str:
    """'Purchase Order', 'purchase-order' and 'purchase_order' are the same."""
    if not isinstance(name, str) or not name.strip():
        raise ValueError("Each document name must be non-empty text.")
    return re.sub(r"[\s\-_]+", "_", name.strip().casefold())


def _invoice_number_key(number: str) -> str:
    """'INV-001', 'inv 001' and 'INV/001' are the same invoice number."""
    key = "".join(ch for ch in number.casefold() if ch.isalnum())
    # A number made only of symbols is compared as written.
    return key or number.strip()


def _account_key(account: object) -> str:
    """Remove spaces and hyphens, and uppercase. Errors never show the value."""
    if not isinstance(account, str):
        raise ValueError("Bank account must be text.")
    key = re.sub(r"[\s\-]", "", account).upper()
    if not _ACCOUNT.fullmatch(key):
        raise ValueError("Bank account must be 5 to 34 letters or digits.")
    return key


def _past_invoices(
    invoice: InvoiceRecord, history: Sequence[InvoiceRecord]
) -> list[InvoiceRecord]:
    """This supplier's other invoices. The invoice itself is left out."""
    if not all(isinstance(item, InvoiceRecord) for item in history):
        raise ValueError("history must contain only InvoiceRecord objects.")
    return [
        item
        for item in history
        if item.supplier_id == invoice.supplier_id
        and item.invoice_id != invoice.invoice_id
    ]


def check_missing_documents(
    documents: Collection[str], settings: RiskSettings = DEFAULT_SETTINGS
) -> CheckResult:
    """Flag required documents that were not supplied.

    Only the names are checked, not the contents of any file.
    """
    if isinstance(documents, (str, bytes)) or not isinstance(documents, Collection):
        raise ValueError("documents must be a list or set of document names.")
    supplied = {_document_key(name) for name in documents}
    required = {_document_key(name) for name in settings.required_documents}
    missing = sorted(required - supplied)
    if missing:
        return CheckResult(
            CheckName.MISSING_DOCUMENTS,
            CheckStatus.FLAGGED,
            f"Required documents are missing: {', '.join(missing)}.",
            "Collect the missing documents before paying.",
        )
    return CheckResult(
        CheckName.MISSING_DOCUMENTS,
        CheckStatus.CLEAR,
        "All required documents were listed.",
    )


def check_duplicate_invoice(
    invoice: InvoiceRecord, history: Sequence[InvoiceRecord]
) -> CheckResult:
    """Flag an invoice that looks like one already on record.

    Two signals, both for the same supplier:

    1. the same invoice number (ignoring case, spaces and punctuation);
    2. a different number but the same amount, currency and invoice date.
    """
    past = _past_invoices(invoice, history)
    if not past:
        return CheckResult(
            CheckName.DUPLICATE_INVOICE,
            CheckStatus.NOT_CHECKED,
            "No past invoices for this supplier, so duplicates cannot be checked.",
            "Confirm manually that this invoice has not been paid already.",
        )

    key = _invoice_number_key(invoice.invoice_number)
    same_number = [p for p in past if _invoice_number_key(p.invoice_number) == key]
    if same_number:
        return CheckResult(
            CheckName.DUPLICATE_INVOICE,
            CheckStatus.FLAGGED,
            "This supplier already has an invoice with the same number.",
            "Compare both invoices and confirm this one is not already paid.",
            tuple(p.invoice_id for p in same_number),
        )

    same_details = [
        p
        for p in past
        if (p.amount, p.currency, p.invoice_date)
        == (invoice.amount, invoice.currency, invoice.invoice_date)
    ]
    if same_details:
        return CheckResult(
            CheckName.DUPLICATE_INVOICE,
            CheckStatus.FLAGGED,
            "Another invoice from this supplier has the same amount, currency "
            "and date under a different number.",
            "Ask the supplier whether these are two separate charges.",
            tuple(p.invoice_id for p in same_details),
        )

    return CheckResult(
        CheckName.DUPLICATE_INVOICE,
        CheckStatus.CLEAR,
        f"No duplicate found among {len(past)} past invoice(s).",
    )


def check_beneficiary_change(
    payment_account: str, verified_account: Optional[str]
) -> CheckResult:
    """Flag a payment account that differs from the supplier's verified one.

    Full account numbers are never put into the result.
    """
    current = _account_key(payment_account)
    if verified_account is None:
        return CheckResult(
            CheckName.BENEFICIARY_CHANGE,
            CheckStatus.NOT_CHECKED,
            "No verified account is on record for this supplier.",
            "Verify the account with the supplier using a known contact.",
        )
    known = _account_key(verified_account)
    if current != known:
        return CheckResult(
            CheckName.BENEFICIARY_CHANGE,
            CheckStatus.FLAGGED,
            f"The account ending {current[-4:]} differs from the verified "
            f"account ending {known[-4:]}.",
            "Do not pay until the supplier confirms the change by phone, using "
            "a number you already trust (not one from the new invoice or email).",
        )
    return CheckResult(
        CheckName.BENEFICIARY_CHANGE,
        CheckStatus.CLEAR,
        "The account matches the verified account.",
    )


def check_unusual_amount(
    invoice: InvoiceRecord,
    history: Sequence[InvoiceRecord],
    settings: RiskSettings = DEFAULT_SETTINGS,
) -> CheckResult:
    """Flag an amount far above the supplier's usual amount.

    Compares only with past invoices in the same currency, so no exchange
    rates are needed. Uses the median (middle value), which one very large
    past invoice cannot drag upwards the way it would an average.
    """
    amounts = [
        p.amount
        for p in _past_invoices(invoice, history)
        if p.currency == invoice.currency
    ]
    needed = settings.min_history_for_amount_check
    if len(amounts) < needed:
        return CheckResult(
            CheckName.UNUSUAL_AMOUNT,
            CheckStatus.NOT_CHECKED,
            f"Only {len(amounts)} past {invoice.currency} invoice(s); "
            f"at least {needed} are needed to judge the amount.",
            "Check the amount against the purchase order.",
        )

    usual: Decimal = median(amounts)
    limit = usual * settings.large_amount_multiplier
    if invoice.amount > limit:
        return CheckResult(
            CheckName.UNUSUAL_AMOUNT,
            CheckStatus.FLAGGED,
            f"{invoice.currency} {invoice.amount} is more than "
            f"{settings.large_amount_multiplier} times this supplier's median of "
            f"{invoice.currency} {usual}.",
            "Confirm the amount against the purchase order and with an approver.",
        )
    return CheckResult(
        CheckName.UNUSUAL_AMOUNT,
        CheckStatus.CLEAR,
        f"The amount is within the usual range (median {invoice.currency} {usual}).",
    )


def run_all_checks(
    invoice: InvoiceRecord,
    history: Sequence[InvoiceRecord],
    documents: Collection[str],
    payment_account: str,
    verified_account: Optional[str],
    settings: RiskSettings = DEFAULT_SETTINGS,
) -> tuple[CheckResult, ...]:
    """Run all four checks and return their results in a fixed order.

    Raises:
        ValueError: If any input is invalid.
    """
    if not isinstance(invoice, InvoiceRecord):
        raise ValueError("invoice must be an InvoiceRecord.")
    return (
        check_missing_documents(documents, settings),
        check_duplicate_invoice(invoice, history),
        check_beneficiary_change(payment_account, verified_account),
        check_unusual_amount(invoice, history, settings),
    )
