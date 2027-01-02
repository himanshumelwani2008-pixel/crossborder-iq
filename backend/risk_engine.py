"""Explainable risk engine for CrossBorder IQ (Backend B).

A pure function of its inputs: no storage, network, clock or randomness, so
the same input and settings always give the same result. It reuses the
checks in ``backend.risk_rules`` and the thresholds in ``ScoringSettings``.

Scoring: every factor belongs to a *group* (one underlying anomaly). Only the
largest weight in each group counts, the group values are added, and the
total is capped at 100. The score is a review priority, not a probability.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from statistics import median
from types import MappingProxyType
from typing import Optional

from backend.risk_models import (
    CheckResult, CheckStatus, InvoiceRecord, Recommendation, RiskLevel,
    RiskSettings, ScoringSettings, Severity,
)
from backend.risk_bank import Reconciliation
from backend.risk_reconciliation import (
    reference_key,
)
from backend.risk_records import PaymentData, SupplierData
from backend.risk_rules import (
    _account_key, check_beneficiary_change, check_duplicate_invoice,
    check_missing_documents, check_unusual_amount,
)
from backend.risk_scoring import classify_score

ENGINE_VERSION = "rules-1.1.0"

# factor code -> (category, group, default weight). Hackathon assumptions.
FACTORS: Mapping[str, tuple[str, str, int]] = MappingProxyType({
    "SUPPLIER_UNKNOWN": ("supplier", "supplier_record", 30),
    "SUPPLIER_NEW": ("supplier", "supplier_new", 10),
    "NEW_COUNTRY": ("supplier", "new_country", 30),
    "SUPPLIER_CURRENCY_MISMATCH": ("supplier", "supplier_currency", 15),
    "BENEFICIARY_CHANGED": ("supplier", "beneficiary", 60),
    "ACCOUNT_NOT_PREVIOUSLY_PAID": ("payment", "beneficiary", 40),
    "ACCOUNT_SHARED_BY_SUPPLIERS": ("supplier", "beneficiary", 40),
    "INVOICE_NOT_FOUND": ("invoice", "invoice_record", 40),
    "DUPLICATE_INVOICE": ("invoice", "duplicate", 60),
    "CONFLICTING_INVOICE_ID": ("invoice", "duplicate", 60),
    "REPEATED_AMOUNT": ("invoice", "duplicate", 30),
    "UNUSUAL_INVOICE_AMOUNT": ("invoice", "amount_size", 30),
    "MISSING_DOCUMENTS": ("invoice", "documents", 30),
    "MULTIPLE_PAYMENTS_FOR_INVOICE": ("payment", "duplicate", 60),
    "DUPLICATE_PAYMENT_REFERENCE": ("payment", "duplicate", 50),
    "UNUSUAL_PAYMENT_AMOUNT": ("payment", "amount_size", 30),
    "HIGH_PAYMENT_FREQUENCY": ("payment", "frequency", 20),
    "FEE_OUTLIER": ("payment", "fee", 30),
    "SETTLEMENT_OVERDUE": ("payment", "settlement", 30),
    "SUPPLIER_ID_MISMATCH": ("cross_record", "linkage", 60),
    "CURRENCY_MISMATCH": ("cross_record", "invoice_currency", 40),
    "OVERPAYMENT": ("cross_record", "invoice_amount", 40),
    "UNDERPAYMENT": ("cross_record", "invoice_amount", 15),
    "BANK_UNMATCHED": ("bank", "bank_match", 10),
    "BANK_POSSIBLE_MATCH": ("bank", "bank_match", 10),
    "BANK_REFERENCE_MISMATCH": ("bank", "bank_match", 30),
    "BANK_DUPLICATE_REFERENCE": ("bank", "duplicate_debit", 50),
    "BANK_AMOUNT_MISMATCH": ("bank", "bank_amount", 40),
    "BANK_CURRENCY_MISMATCH": ("bank", "bank_currency", 40),
    "MODEL_REVIEW_FLAG": ("model", "model", 30),
})

#: If one of these checks cannot run, the score is lifted to the MEDIUM floor.
CRITICAL_CHECKS = (
    "invoice_link", "duplicate_invoice", "duplicate_payment", "beneficiary", "amount")

_INACTIVE_STATUSES = {"failed", "cancelled", "canceled", "rejected"}
#: A returned payment did not pay the invoice, so a retry is not a duplicate.
_NOT_DUPLICATES = _INACTIVE_STATUSES | {"returned"}
#: Money has arrived, even if no credited_date was reported.
_SETTLED_STATUSES = {"credited", "completed"}


@dataclass(frozen=True)
class EngineSettings:
    """All adjustable values. ``weights`` overrides defaults by factor code."""

    rules: RiskSettings = RiskSettings()
    scoring: ScoringSettings = ScoringSettings()
    weights: Mapping[str, int] = field(default_factory=dict)
    repeated_amount_days: int = 365
    recurring_min_earlier: int = 2  # this many earlier copies = a regular charge
    fee_multiplier: Decimal = Decimal("2.5")
    fee_size_band: Decimal = Decimal("2")  # compare payments within 1/2x to 2x
    settlement_min_history: int = 20
    settlement_multiplier: int = 2  # times the provider's 90th percentile
    settlement_min_days: int = 5
    history_gaps_raise_score: bool = False
    frequency_window_days: int = 1
    frequency_limit: int = 4
    new_country_min_history: int = 20
    # bank_amount_tolerance: smallest reconciliation amount gap scored as a risk.
    # bank_date_tolerance_days is unused since Backend C became the only matcher.
    bank_amount_tolerance: Decimal = Decimal("0.0025")
    bank_date_tolerance_days: int = 7
    floor_checks: frozenset[str] = frozenset(CRITICAL_CHECKS)

    def __post_init__(self) -> None:
        for code, weight in self.weights.items():
            if code not in FACTORS:
                raise ValueError(f"Unknown factor code: {code}.")
            if isinstance(weight, bool) or not isinstance(weight, int) or not 0 <= weight <= 100:
                raise ValueError(f"Weight for {code} must be an int from 0 to 100.")
        for name in ("repeated_amount_days", "frequency_window_days", "frequency_limit",
                     "new_country_min_history", "bank_date_tolerance_days",
                     "recurring_min_earlier", "settlement_min_history",
                     "settlement_multiplier", "settlement_min_days"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise ValueError(f"{name} must be an int of 1 or more.")
        tolerance = self.bank_amount_tolerance
        if not isinstance(tolerance, Decimal) or not Decimal("0") <= tolerance < 1:
            raise ValueError("bank_amount_tolerance must be a Decimal from 0 to below 1.")
        if not isinstance(self.floor_checks, frozenset) or not self.floor_checks <= set(CRITICAL_CHECKS):
            raise ValueError("floor_checks must be a frozenset drawn from CRITICAL_CHECKS.")
        for name in ("fee_multiplier", "fee_size_band"):
            value = getattr(self, name)
            if not isinstance(value, Decimal) or not value.is_finite() or value <= 1:
                raise ValueError(f"{name} must be a Decimal above 1.")
        if not isinstance(self.history_gaps_raise_score, bool):
            raise ValueError("history_gaps_raise_score must be True or False.")
        object.__setattr__(self, "weights", MappingProxyType(dict(self.weights)))

    def weight(self, code: str) -> int:
        return self.weights.get(code, FACTORS[code][2])


@dataclass(frozen=True)
class AssessmentInput:
    """Everything the engine may look at.

    Histories must contain only records that existed before this payment.
    ``None`` means "not available"; an empty tuple means "known to be empty".
    """

    payment: PaymentData
    invoice: Optional[InvoiceRecord] = None
    supplier: Optional[SupplierData] = None
    invoice_history: Optional[tuple[InvoiceRecord, ...]] = None
    payment_history: Optional[tuple[PaymentData, ...]] = None
    documents: Optional[tuple[str, ...]] = None
    #: Backend C's conclusion for this payment. None = not reconciled.
    reconciliation: Optional[Reconciliation] = None
    reconciliation_note: Optional[str] = None
    other_supplier_accounts: tuple[str, ...] = ()
    paid_countries: Optional[tuple[str, ...]] = None
    anomaly_flag: Optional[bool] = None
    anomaly_note: Optional[str] = None
    data_warnings: tuple[str, ...] = ()
    #: Date of this assessment. None = before payment: no settlement check.
    as_of: Optional[date] = None


@dataclass(frozen=True)
class RiskFactor:
    code: str
    category: str
    severity: Severity
    weight: int
    points: int
    reason: str
    recommended_action: str
    evidence: tuple[str, ...]


@dataclass(frozen=True)
class EngineResult:
    risk_score: int
    risk_level: RiskLevel
    recommendation: Recommendation
    factors: tuple[RiskFactor, ...]
    checks_not_run: tuple[str, ...]
    insufficient_history: tuple[str, ...]
    data_confidence: str  # "HIGH", "MEDIUM" or "LOW": how much could be checked
    warnings: tuple[str, ...]
    explanation: str


class _Collector:
    def __init__(self, settings: EngineSettings) -> None:
        self.settings = settings
        self.found: list[tuple[str, str, str, tuple[str, ...]]] = []
        self.not_run: list[str] = []
        self.history_gaps: list[str] = []
        self.unavailable: list[str] = []
        self.unresolved: list[str] = []  # must not look low-risk
        self.warnings: list[str] = []

    def add(self, code: str, reason: str, action: str, *evidence: str) -> None:
        self.found.append((code, reason, action, tuple(evidence)))

    def skip(self, check: str, why: str, history: bool = False) -> None:
        """``history``: the data loaded fine but there are too few past records."""
        self.not_run.append(check)
        (self.history_gaps if history else self.unavailable).append(check)
        self.warnings.append(f"{check} not checked: {why}")

    def take(self, result: CheckResult, check: str, code: str, *evidence: str,
             history: bool = False) -> None:
        """Turn a Module 1 result into a factor or a warning."""
        if result.status == CheckStatus.FLAGGED:
            self.add(code, result.explanation, result.recommendation or "Review.",
                     *evidence, *(f"invoice:{i}" for i in result.related_ids))
        elif result.status == CheckStatus.NOT_CHECKED:
            self.skip(check, result.explanation, history)


def _check_invoice(data: AssessmentInput, c: _Collector) -> None:
    payment, invoice, settings = data.payment, data.invoice, c.settings
    if data.documents is None:
        c.skip("documents", "no document list was supplied.")
    else:
        c.take(check_missing_documents(data.documents, settings.rules),
               "documents", "MISSING_DOCUMENTS", f"invoice:{payment.invoice_id}")

    if invoice is None:
        c.add("INVOICE_NOT_FOUND", "The payment refers to an invoice that was not found.",
              "Obtain the invoice before paying.", f"invoice:{payment.invoice_id}")
        c.skip("invoice_link", "no invoice record.")
        c.skip("duplicate_invoice", "no invoice record.")
        return

    me = (f"payment:{payment.payment_id}", f"invoice:{invoice.invoice_id}")
    if invoice.invoice_id != payment.invoice_id:
        raise ValueError("The invoice does not belong to this payment's invoice_id.")
    if invoice.supplier_id != payment.supplier_id:
        c.add("SUPPLIER_ID_MISMATCH", "The payment and invoice name different suppliers.",
              "Stop and confirm which supplier should be paid.", *me)
    if invoice.currency != payment.currency:
        c.add("CURRENCY_MISMATCH",
              f"Invoice currency {invoice.currency} but payment currency {payment.currency}.",
              "Correct the payment or obtain a matching invoice.", *me)
    elif payment.amount > invoice.amount:
        c.add("OVERPAYMENT", "The payment is larger than the invoice.",
              "Confirm the amount before paying.", *me)
    elif payment.amount < invoice.amount:
        c.add("UNDERPAYMENT", "The payment is smaller than the invoice (may be a part payment).",
              "Confirm that a part payment is intended.", *me)

    history = data.invoice_history
    if history is None:
        c.skip("duplicate_invoice", "invoice history is unavailable.")
        return
    conflicting = [i for i in history if i.invoice_id == invoice.invoice_id and i != invoice]
    if conflicting:
        c.add("CONFLICTING_INVOICE_ID", "The same invoice_id exists with different details.",
              "Ask the data owner which record is correct.", f"invoice:{invoice.invoice_id}")
    result = check_duplicate_invoice(invoice, history)
    c.take(result, "duplicate_invoice", "DUPLICATE_INVOICE", *me, history=True)
    if result.status == CheckStatus.CLEAR:
        window = timedelta(days=settings.repeated_amount_days)
        repeats = [
            i for i in history
            if i.invoice_id != invoice.invoice_id and i.supplier_id == invoice.supplier_id
            and (i.amount, i.currency) == (invoice.amount, invoice.currency)
            and abs(invoice.invoice_date - i.invoice_date) <= window
        ]
        if repeats and len(repeats) < settings.recurring_min_earlier:
            c.add("REPEATED_AMOUNT",
                  "Same supplier and exact amount as an earlier invoice with another number.",
                  "Confirm this is a separate charge (recurring fees can be genuine).",
                  *me, *(f"invoice:{i.invoice_id}" for i in repeats))


def _check_amount(data: AssessmentInput, c: _Collector) -> None:
    payment, rules = data.payment, c.settings.rules
    ran = False
    if data.invoice is not None and data.invoice_history is not None:
        result = check_unusual_amount(data.invoice, data.invoice_history, rules)
        if result.status != CheckStatus.NOT_CHECKED:
            ran = True
            c.take(result, "amount", "UNUSUAL_INVOICE_AMOUNT", f"invoice:{data.invoice.invoice_id}")
    if data.payment_history is not None:
        past = [p.amount for p in data.payment_history
                if p.supplier_id == payment.supplier_id and p.currency == payment.currency
                and p.payment_id != payment.payment_id]
        if len(past) >= rules.min_history_for_amount_check:
            ran = True
            usual = median(past)
            if payment.amount > usual * rules.large_amount_multiplier:
                c.add("UNUSUAL_PAYMENT_AMOUNT",
                      f"{payment.currency} {payment.amount} is more than "
                      f"{rules.large_amount_multiplier} times the median payment {usual}.",
                      "Confirm the amount with an approver.", f"payment:{payment.payment_id}")
    if not ran:
        loaded = data.payment_history is not None and data.invoice_history is not None
        c.skip("amount", "not enough past records for this supplier and currency.", loaded)


def _check_payment_history(data: AssessmentInput, c: _Collector) -> None:
    payment, settings = data.payment, c.settings
    if data.payment_history is None:
        c.skip("duplicate_payment", "payment history is unavailable.")
        return
    others = [p for p in data.payment_history
              if p.payment_id != payment.payment_id
              and (p.status or "").casefold() not in _INACTIVE_STATUSES]
    me = f"payment:{payment.payment_id}"
    live = [p for p in others if (p.status or "").casefold() not in _NOT_DUPLICATES]
    same_invoice = [p for p in live if p.invoice_id == payment.invoice_id]
    if same_invoice:
        c.add("MULTIPLE_PAYMENTS_FOR_INVOICE", "This invoice already has another payment.",
              "Check the earlier payment before sending this one.",
              me, *(f"payment:{p.payment_id}" for p in same_invoice))
    if reference_key(payment.reference):
        same_ref = [p for p in live if reference_key(p.reference) == reference_key(payment.reference)]
        if same_ref:
            c.add("DUPLICATE_PAYMENT_REFERENCE", "Another payment uses the same reference.",
                  "Confirm this is not the same payment twice.",
                  me, *(f"payment:{p.payment_id}" for p in same_ref))
    if payment.sent_at is not None:
        start = payment.sent_at - timedelta(days=settings.frequency_window_days)
        recent = [p for p in others if p.supplier_id == payment.supplier_id
                  and p.sent_at is not None and start <= p.sent_at <= payment.sent_at]
        if len(recent) + 1 >= settings.frequency_limit:
            c.add("HIGH_PAYMENT_FREQUENCY",
                  f"{len(recent) + 1} payments to this supplier within "
                  f"{settings.frequency_window_days} day(s).",
                  "Check the payments are all intended.",
                  me, *(f"payment:{p.payment_id}" for p in recent))


def _check_supplier(data: AssessmentInput, c: _Collector) -> None:
    payment, supplier = data.payment, data.supplier
    ref = f"supplier:{payment.supplier_id}"
    if supplier is not None and supplier.supplier_id != payment.supplier_id:
        raise ValueError("The supplier record does not match the payment's supplier_id.")
    if supplier is None:
        c.add("SUPPLIER_UNKNOWN", "No supplier record was found for this supplier_id.",
              "Confirm the supplier before paying.", ref)
    elif supplier.currency and supplier.currency != payment.currency:
        c.add("SUPPLIER_CURRENCY_MISMATCH",
              f"The supplier usually bills in {supplier.currency}.",
              "Confirm the currency.", ref)
    history = data.payment_history
    mine = [p for p in history or () if p.supplier_id == payment.supplier_id
            and p.payment_id != payment.payment_id]
    if history is not None and not mine:
        c.add("SUPPLIER_NEW", "No earlier payment to this supplier. New is not the same as risky.",
              "Complete normal new-supplier checks.", ref)
    if (supplier is not None and supplier.country and data.paid_countries is not None
            and len(history or ()) >= c.settings.new_country_min_history
            and supplier.country not in data.paid_countries):
        c.add("NEW_COUNTRY", f"First payment to country {supplier.country}.",
              "Confirm the supplier's country and account.", ref)

    account = payment.beneficiary_account or ""
    if not account.strip():
        c.skip("beneficiary", "the payment has no beneficiary account.")
        return
    current = _account_key(account)
    verified = supplier.bank_account if supplier else None
    result = check_beneficiary_change(account, verified or None)
    if result.status == CheckStatus.FLAGGED:
        c.take(result, "beneficiary", "BENEFICIARY_CHANGED", ref, f"payment:{payment.payment_id}")
    paid_before = {_account_key(p.beneficiary_account) for p in mine
                   if (p.beneficiary_account or "").strip()}
    if paid_before and current not in paid_before:
        c.add("ACCOUNT_NOT_PREVIOUSLY_PAID",
              f"The account ending {current[-4:]} was never paid for this supplier before.",
              "Verify the account with a trusted contact.", ref, f"payment:{payment.payment_id}")
    if current in {_account_key(a) for a in data.other_supplier_accounts if a.strip()}:
        c.add("ACCOUNT_SHARED_BY_SUPPLIERS",
              f"The account ending {current[-4:]} is also linked to another supplier.",
              "Investigate why two suppliers share an account.", ref)
    if not verified and not paid_before:
        c.skip("beneficiary", "no supplier account and no earlier paid account to compare.")


def _within_tolerance(gap: object, expected: Optional[Decimal], tolerance: Decimal) -> bool:
    """True only for a readable gap no larger than max(INR 1, expected * tolerance)."""
    if gap is None or expected is None:
        return False
    try:
        size = abs(Decimal(str(gap)))
    except InvalidOperation:
        return False
    return size.is_finite() and size <= max(Decimal("1"), expected * tolerance)


def _check_bank(data: AssessmentInput, c: _Collector) -> None:
    """Turn Backend C's structured result into factors. No matching happens here."""
    payment, rec = data.payment, data.reconciliation
    settled = (payment.status or "").casefold() in _SETTLED_STATUSES
    monitoring = data.as_of is not None
    if rec is None:
        why = data.reconciliation_note or "Not reconciled; no bank signals were checked."
        if not monitoring:
            c.warnings.append(why)
            return
        c.skip("reconciliation", why)
        if settled:  # the money should have left, and nothing confirms it
            c.unresolved.append("reconciliation")
        return
    if rec.confirmed and not rec.candidates:
        return
    # Rows Backend C lists beside a confirmation (Option A) are still under review:
    # they are scored like any other candidate, and unresolved evidence keeps the
    # floor, so keeping the confirmation never lowers the score.
    if rec.confirmed:
        c.warnings.append("A confirmed bank debit exists, but Backend C lists other bank "
                          "rows for this payment for review.")
        c.unresolved.append("reconciliation")
    me, run = f"payment:{payment.payment_id}", f"reconciliation_run:{rec.run_id}"

    def refs(item):
        line = item.get("bank_line_id")
        return (me, run, f"bank_line:{line}") if line else (me, run)

    for item in rec.candidates:
        listed = [p["code"] for p in item["problems"]]
        codes = set(listed)
        # Every code Backend C reported stays visible, whatever is scored below.
        c.warnings.append("Reconciliation needs review: "
                          + (", ".join(dict.fromkeys(listed)) or item["method"]) + ".")

        def under_review() -> None:
            c.skip("reconciliation", "Backend C has this bank line under review: "
                   + (", ".join(sorted(codes)) or item["method"]) + ".")
            c.unresolved.append("reconciliation")

        if "REFERENCE_DUPLICATE" in codes:
            c.add("BANK_DUPLICATE_REFERENCE",
                  "Reconciliation found this payment reference used more than once.",
                  "Check whether the money left more than once.", *refs(item))
        elif "CURRENCY_NOT_INR" in codes:
            c.add("BANK_CURRENCY_MISMATCH", "A bank line with this reference is not in INR.",
                  "Check the statement line.", *refs(item))
        elif item["method"] == "reference_conflict" and "AMOUNT_MISMATCH" in codes:
            # The tolerance decides only whether the amount itself is a risk factor.
            if not _within_tolerance(item.get("amount_difference_inr"), payment.total_debit_inr,
                                     c.settings.bank_amount_tolerance):
                c.add("BANK_AMOUNT_MISMATCH",
                      f"Bank debit differs from the estimated outlay by INR "
                      f"{item.get('amount_difference_inr')}.", "Reconcile the difference.",
                      *refs(item))
            elif codes - {"AMOUNT_MISMATCH"}:
                under_review()
        elif item["method"] == "suggestion" and "REFERENCE_NOT_ON_PAYMENT" in codes:
            c.add("BANK_REFERENCE_MISMATCH",
                  "A bank debit fits this payment but carries a reference on no payment.",
                  "Confirm with the bank which payment this debit is.", *refs(item))
        elif item["method"] in ("suggestion", "ambiguous"):
            c.add("BANK_POSSIBLE_MATCH", "A bank line may belong to this payment.",
                  "A person should confirm the match.", *refs(item))
        else:
            under_review()
    if rec.candidates:
        return
    if not rec.unmatched:
        c.warnings.append("No bank debit is expected for this payment yet.")
    elif (payment.sent_at is None or rec.statement_from is None or rec.statement_to is None
          or not rec.statement_from <= payment.sent_at.date() <= rec.statement_to):
        why = "The bank statement does not cover this payment's date."
        if monitoring:
            c.skip("reconciliation", why)
        else:
            c.warnings.append(why)
    elif settled:
        c.add("BANK_UNMATCHED", "Marked settled but no bank line was found. "
              "This may be missing data, not wrongdoing.",
              "Check the statement covers this date.", me, run)
    else:
        c.warnings.append("No bank line yet; the payment may not have been debited.")


def _check_fee(data: AssessmentInput, c: _Collector) -> None:
    """Compare the fee rate with similar-sized payments through the same provider."""
    payment, settings = data.payment, c.settings

    def size_and_rate(p: PaymentData) -> Optional[tuple[Decimal, Decimal]]:
        if p.fees_incl_gst_inr is None or p.mid_market_rate is None:
            return None
        size = p.amount * p.mid_market_rate
        return size, p.fees_incl_gst_inr / size

    if payment.pricing_approval:
        c.warnings.append("Fee not compared: this payment uses unconfirmed demo pricing.")
        return
    mine = size_and_rate(payment)
    if mine is None or payment.provider_id is None or data.payment_history is None:
        c.warnings.append("Fee not compared: fee data or payment history is missing.")
        return
    size, rate = mine
    band = settings.fee_size_band
    past = []
    for p in data.payment_history:
        if p.provider_id == payment.provider_id and not p.pricing_approval:
            other = size_and_rate(p)
            if other and size / band <= other[0] <= size * band:
                past.append(other[1])
    if len(past) < settings.rules.min_history_for_amount_check or median(past) <= 0:
        c.warnings.append("Fee not compared: too few similar payments for this provider.")
        return
    usual = median(past)
    if rate > usual * settings.fee_multiplier:
        c.add("FEE_OUTLIER",
              f"Fees are {rate * 100:.2f}% of the payment; similar payments through "
              f"{payment.provider_id} are about {usual * 100:.2f}%.",
              "Ask the provider to explain the fee.", f"payment:{payment.payment_id}")


def _check_settlement(data: AssessmentInput, c: _Collector) -> None:
    """After sending only. Flags settlement much slower than this provider's norm."""
    payment, settings, today = data.payment, c.settings, data.as_of
    if (today is None or payment.sent_at is None or payment.sent_at.date() > today
            or (payment.status or "").casefold() in _NOT_DUPLICATES):
        return
    sent = payment.sent_at.date()
    past = sorted(
        (p.credited_date - p.sent_at.date()).days for p in data.payment_history or ()
        if p.provider_id == payment.provider_id and p.sent_at is not None
        and p.credited_date is not None and p.credited_date <= today)
    if len(past) < settings.settlement_min_history:
        c.warnings.append("Settlement time not compared: too little provider history.")
        return
    usual = past[(9 * len(past) - 1) // 10]  # 90th percentile, nearest rank
    limit = max(settings.settlement_min_days, usual * settings.settlement_multiplier)
    credited = payment.credited_date
    if credited is not None and credited <= today:
        waited, what = (credited - sent).days, "took"
    elif (payment.status or "").casefold() in _SETTLED_STATUSES and credited is None:
        c.warnings.append("Marked settled without a date; settlement time unknown.")
        return
    else:
        waited, what = (today - sent).days, "has been waiting"
    if waited > limit:
        c.add("SETTLEMENT_OVERDUE",
              f"The payment {what} {waited} days; this provider's limit here is {limit} "
              f"(90th percentile {usual}).",
              "Ask the provider or bank to trace the payment.", f"payment:{payment.payment_id}")


def evaluate(data: AssessmentInput, settings: EngineSettings = EngineSettings()) -> EngineResult:
    """Run every check and score the result.

    Raises:
        ValueError: If the inputs are invalid or do not belong together.
    """
    if not isinstance(data, AssessmentInput) or not isinstance(data.payment, PaymentData):
        raise ValueError("An AssessmentInput with PaymentData is required.")
    c = _Collector(settings)
    c.warnings.extend(data.data_warnings)
    _check_invoice(data, c)
    _check_amount(data, c)
    _check_payment_history(data, c)
    _check_supplier(data, c)
    _check_bank(data, c)
    _check_fee(data, c)
    _check_settlement(data, c)

    if data.anomaly_flag:
        c.add("MODEL_REVIEW_FLAG", "The Data team's synthetic demo model flagged this payment.",
              "Review manually; the model is not proof of anything.",
              f"payment:{data.payment.payment_id}")
    if data.anomaly_note:
        c.warnings.append(data.anomaly_note)

    # Count only the largest weight in each group.
    best: dict[str, tuple[int, int]] = {}
    for index, (code, *_rest) in enumerate(c.found):
        group, weight = FACTORS[code][1], settings.weight(code)
        if group not in best or weight > best[group][0]:
            best[group] = (weight, index)
    # The model sees the same data as the rules, so it never adds on top of them.
    if "model" in best and any(w > 0 for g, (w, _) in best.items() if g != "model"):
        best["model"] = (0, best["model"][1])
    counted = {index: weight for weight, index in best.values()}

    scoring = settings.scoring
    factors = []
    for index, (code, reason, action, evidence) in enumerate(c.found):
        weight = settings.weight(code)
        severity = (Severity.HIGH if weight >= scoring.high_threshold else
                    Severity.MEDIUM if weight >= scoring.medium_threshold else Severity.LOW)
        factors.append(RiskFactor(code, FACTORS[code][0], severity, weight,
                                  counted.get(index, 0), reason, action, evidence))

    total = sum(f.points for f in factors)
    not_run = tuple(dict.fromkeys(c.not_run))
    unavailable = [n for n in dict.fromkeys(c.unavailable) if n in CRITICAL_CHECKS]
    gaps = tuple(dict.fromkeys(c.history_gaps))
    # Missing data lifts the score; having little history does not (by default).
    lifting = [n for n in unavailable if n in settings.floor_checks]
    if settings.history_gaps_raise_score:
        lifting += [n for n in gaps if n in settings.floor_checks]
    lifting += c.unresolved
    floored = bool(lifting) and total < scoring.not_checked_minimum_score
    if floored:
        total = scoring.not_checked_minimum_score
    score = min(total, 100)
    level = classify_score(score, scoring)
    key_gaps = [n for n in gaps if n in CRITICAL_CHECKS]
    confidence = ("LOW" if unavailable or c.unresolved or len(key_gaps) > 1
                  else "MEDIUM" if key_gaps or "reconciliation" in not_run else "HIGH")
    recommendation = {
        RiskLevel.LOW: Recommendation.CONTINUE_STANDARD_CHECKS,
        RiskLevel.MEDIUM: Recommendation.REVIEW_REQUIRED,
    }.get(level, Recommendation.MANUAL_REVIEW_BEFORE_PAYMENT)

    parts = [f"Risk score {score}/100 ({level.value})."]
    parts += [f"{f.code} (+{f.points}): {f.reason}" for f in factors]
    if not_run:
        parts.append("Not checked: " + ", ".join(not_run) + ".")
    if gaps:
        parts.append("Too little history for: " + ", ".join(gaps) +
                     ". This lowers confidence; it is not evidence of risk.")
    parts.append(f"Data confidence: {confidence}.")
    if floored:
        parts.append(f"Raised to {score} because a key check could not run; unknown is not safe.")
    if not factors and not not_run:
        parts.append("No risk factors found. This does not guarantee safety.")
    parts.append("This is a rule-based review priority, not a fraud probability.")
    return EngineResult(score, level, recommendation, tuple(factors), not_run, gaps, confidence,
                        tuple(dict.fromkeys(c.warnings)), " ".join(parts))
