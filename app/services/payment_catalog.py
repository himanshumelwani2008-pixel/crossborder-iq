"""One view over the mock, API-created and Priority 3 payments."""

from typing import Any

from app.loaders import priority3
from app.mocks.payment_details import PAYMENT_DETAILS
from app.schemas.canonical import HistoryEntry, Payment, PaymentQuery
from app.services import payment_repository, payment_store


def _mock_payment(number) -> Payment:
    """Show a TEMPORARY mock payment, with its live status, in the canonical shape."""
    stored = payment_store.get_payment(number)
    details: dict[str, Any] = PAYMENT_DETAILS[number]
    history = [
        HistoryEntry(
            status=event["status"], changed_at=event["changed_at"],
            changed_on=event["changed_at"].astimezone(priority3.IST).date(),
            reason=event["reason"])
        for event in stored["history"]
    ]
    sent = next((e.changed_at for e in history if e.status.value == "INITIATED"), None)
    unknown = dict.fromkeys([
        "invoice_id", "supplier_id", "provider_id", "provider_name", "amount",
        "currency", "mid_market_rate", "fx_markup_cost_inr", "fees_incl_gst_inr",
        "total_cost_inr", "processing_start_date", "credited_date",
    ])
    return Payment(
        **unknown,
        payment_id=str(number), source_generation="mock",
        supplier_name=details["supplier_name"], reference=details["reference"],
        total_debit_inr=details["expected_debit_inr"],
        expected_debit_source="mock_value",
        status=stored["status"],
        sent_at=sent.astimezone(priority3.IST) if sent else None,
        is_mock=True, history=history,
    )


def find(payment_id: str):
    """Return (payment or None, whether Priority 3 data is loaded)."""
    dataset = priority3.current_dataset()
    for number in PAYMENT_DETAILS:
        if payment_id == str(number):
            return _mock_payment(number), dataset is not None
    found = dataset.payments.get(payment_id) if dataset else None
    if found is None and payment_id.startswith("PAY-"):
        found = payment_repository.get(payment_id)
    return found, dataset is not None


def beneficiary_account(payment: Payment) -> str | None:
    """The account, or None where the source has none. Callers must be authorised."""
    if payment.source_generation == "api":
        return payment_repository.account(payment.payment_id)
    if payment.source_generation == "priority3":
        dataset = priority3.current_dataset()
        return dataset.accounts.get(payment.payment_id) if dataset else None
    return None


def search(query: PaymentQuery):
    """Return (matching page, total matches, whether Priority 3 is loaded).

    Order is stable: mock payments, then API-created, then Priority 3, each by ID.
    """
    dataset = priority3.current_dataset()
    payments = [_mock_payment(number) for number in sorted(PAYMENT_DETAILS)]
    payments += payment_repository.every()
    if dataset:
        payments += [dataset.payments[key] for key in sorted(dataset.payments)]
    for field in ("status", "supplier_id", "invoice_id", "source_generation"):
        wanted = getattr(query, field)
        if wanted is not None:
            payments = [p for p in payments if getattr(p, field) == wanted]
    page = payments[query.offset:query.offset + query.limit]
    return page, len(payments), dataset is not None
