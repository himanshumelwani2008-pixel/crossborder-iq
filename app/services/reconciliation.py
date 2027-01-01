"""Bank statement reconciliation. No web code here.

Question answered: "which bank debit paid which tracked payment?"
This is not risk scoring (Backend B). Nothing here changes a payment's status.

All tolerances are PROVISIONAL and not validated on real data.
"""

import re
from collections import Counter
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from rapidfuzz import fuzz


@dataclass(frozen=True)
class Settings:
    """Provisional matching rules (see docs/backend_c.md)."""

    # Data team's script: the larger of Rs 1 or 0.1%.
    amount_tolerance_inr: Decimal = Decimal("1.00")
    amount_tolerance_rate: Decimal = Decimal("0.001")
    # Without a reference, a payment this close may be SUGGESTED for review.
    review_amount_rate: Decimal = Decimal("0.06")
    # The debit must fall 0 to 5 days after the payment was initiated.
    max_days_after_initiation: int = 5
    min_name_score: int = 85
    # False: a line with no reference is never matched automatically.
    auto_match_without_reference: bool = False


@dataclass(frozen=True)
class PaymentRecord:
    """What reconciliation needs to know about one tracked payment."""

    payment_id: int | str
    status: str
    reference: str | None
    supplier_name: str | None
    expected_debit_inr: Decimal | None  # Backend A's total_rupee_outlay (an estimate)
    initiated_on: date | None


# A line may be auto-matched only to a payment in one of these statuses.
CAN_MATCH = {"INITIATED", "PROCESSING", "COMPLETED"}
# Money should have left the bank, so a missing line is worth reporting.
EXPECTS_DEBIT = CAN_MATCH | {"RETURNED"}

_MAX_AMOUNT = Decimal("1000000000000")
# Bump when a rule or tolerance changes. Stored with every run.
RULES_VERSION = "c-rules-1.1"  # 1.1: evidence is kept across runs


def problem(code, message, field):
    """A stable, machine-readable reason. Callers must not parse ``message``."""
    return {"code": code, "message": message, "field": field}
_NOISE = {
    "OUTWARD", "REMITTANCE", "INC", "LLC", "LTD", "LIMITED", "PTE", "GMBH",
    "KK", "CO", "CORP", "SA", "BV", "AG", "PLC", "WORKS",
}


def normalise_reference(text):
    """'cbq-100 007' and 'CBQ100007' are the same reference."""
    return "".join(c for c in str(text or "").upper() if c.isalnum())


def parse_amount(value: Any):
    """Return (amount, None), or (None, what is wrong)."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return None, "amount is missing"
    if isinstance(value, bool) or not isinstance(value, (str, int, float, Decimal)):
        return None, "amount is not a number"
    try:
        amount = Decimal(str(value).strip())
    except InvalidOperation:
        return None, "amount is not a number"
    if not amount.is_finite() or amount <= 0 or amount > _MAX_AMOUNT:
        return None, "amount is not a valid positive debit"
    return amount, None


def parse_date(value: Any):
    """Accept only a real date written as YYYY-MM-DD."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return None, "value date is missing"
    if isinstance(value, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", value.strip()):
        try:
            return date.fromisoformat(value.strip()), None
        except ValueError:
            pass
    return None, "value date is invalid (expected a real date as YYYY-MM-DD)"


def _name_words(text):
    words = re.findall(r"[A-Z0-9]+", str(text or "").upper())
    return [w for w in words if w not in _NOISE]


def name_score(supplier_name, description, reference=None):
    """0 to 100 similarity, or None if either side has no name to compare."""
    ref = normalise_reference(reference)
    wanted = _name_words(supplier_name)
    # Cut the reference out first: "ABC-0042" would otherwise split into words
    # and its digits would look like part of the supplier's name.
    text = str(description or "")
    if reference:
        text = re.sub(re.escape(str(reference)), " ", text, flags=re.IGNORECASE)
    found = [w for w in _name_words(text) if w != ref]
    if not wanted or not found:
        return None
    # "Supplier 0057" and "Supplier 0058" look alike but are different firms.
    if {w for w in wanted if w.isdigit()} != {w for w in found if w.isdigit()}:
        return 0
    return round(fuzz.token_sort_ratio(" ".join(wanted), " ".join(found)))


def _tolerance(expected, settings):
    return max(settings.amount_tolerance_inr, expected * settings.amount_tolerance_rate)


def _result(result, method, explanation, line_id=None, payment_id=None,
            candidates=(), amount_difference=None, days=None, score=None,
            problems=()):
    return {
        "result": result,
        "method": method,
        "explanation": explanation,
        "bank_line_id": line_id,
        "payment_id": payment_id,
        "candidate_payment_ids": list(candidates),
        "amount_difference_inr": amount_difference,  # bank minus estimate
        "days_after_initiation": days,
        "name_score": score,
        "problems": list(problems),
    }


def _compare(line, payment):
    """Return (bank minus estimate, days after initiation); None if unknown."""
    difference = days = None
    if line["amount"] is not None and payment.expected_debit_inr is not None:
        difference = line["amount"] - payment.expected_debit_inr
    if line["date"] is not None and payment.initiated_on is not None:
        days = (line["date"] - payment.initiated_on).days
    return difference, days


def _check_reference_match(line, payment, settings):
    """List every reason this same-reference pair cannot be matched."""
    difference, days = _compare(line, payment)
    problems = []
    if payment.status not in CAN_MATCH:
        problems.append(problem(
            "STATUS_NOT_ELIGIBLE", f"payment status is {payment.status}", "status"))
    if difference is None:
        problems.append(problem(
            "AMOUNT_UNKNOWN", "the payment has no expected rupee amount", "total_debit_inr"))
    elif abs(difference) > _tolerance(payment.expected_debit_inr, settings):
        problems.append(problem(
            "AMOUNT_MISMATCH",
            f"bank debit differs from the estimated outlay by Rs {difference:.2f}", "debit_inr"))
    if days is None:
        problems.append(problem("DATE_UNKNOWN", "the payment has no initiation date", "sent_at"))
    elif not 0 <= days <= settings.max_days_after_initiation:
        problems.append(problem(
            "DATE_OUT_OF_WINDOW",
            f"debit is {days} days from initiation (allowed 0 to "
            f"{settings.max_days_after_initiation})", "value_date"))
    return problems, difference, days


def reconcile(payments, transactions, settings=Settings()):
    """Classify every bank line once, and report payments with no line.

    ``transactions`` are dicts with bank_line_id, value_date, debit_inr,
    reference and description. The outcome does not depend on their order.
    """
    lines = []
    id_counts = Counter(t["bank_line_id"] for t in transactions)
    for t in transactions:
        amount, amount_problem = parse_amount(t.get("debit_inr"))
        day, date_problem = parse_date(t.get("value_date"))
        problems = []
        currency = t.get("currency", "INR")
        if str(currency or "").strip().upper() != "INR":
            problems.append(problem(
                "CURRENCY_NOT_INR", "the bank line currency is not INR", "currency"))
            amount, amount_problem = None, None  # never compare a non-INR number
        if amount_problem:
            problems.append(problem("AMOUNT_INVALID", amount_problem, "debit_inr"))
        if date_problem:
            problems.append(problem("DATE_INVALID", date_problem, "value_date"))
        if id_counts[t["bank_line_id"]] > 1:
            problems.append(problem(
                "BANK_LINE_ID_DUPLICATE", "bank line ID appears more than once", "bank_line_id"))
        lines.append({
            "id": t["bank_line_id"], "amount": amount, "date": day,
            "ref": normalise_reference(t.get("reference")),
            "raw_ref": t.get("reference"),
            "description": t.get("description"), "problems": problems,
        })

    by_ref = {}
    for p in payments:
        ref = normalise_reference(p.reference)
        if ref:
            by_ref.setdefault(ref, []).append(p)
    line_refs = Counter(line["ref"] for line in lines if line["ref"])

    results = [None] * len(lines)
    matched = set()  # payment IDs, one bank line each at most
    named = set()    # payment IDs already shown to a reviewer
    open_lines = []  # lines that reference matching could not decide

    # Pass 1: bad data, duplicates and payment references.
    for index, line in enumerate(lines):
        same = by_ref.get(line["ref"], [])
        ids = [p.payment_id for p in same]
        review = method = None
        found_problems = list(line["problems"])
        if line["problems"]:
            review = "Invalid data: " + "; ".join(p["message"] for p in line["problems"])
            method = "invalid_data"
        elif line["ref"] and line_refs[line["ref"]] > 1:
            review = "This reference is on more than one bank line"
            method = "duplicate_reference"
            found_problems.append(problem("REFERENCE_DUPLICATE", review, "reference"))
        elif len(same) > 1:
            review = "This reference belongs to more than one payment"
            method = "duplicate_reference"
            found_problems.append(problem("REFERENCE_DUPLICATE", review, "reference"))
        elif same:
            problems, difference, days = _check_reference_match(line, same[0], settings)
            score = name_score(same[0].supplier_name, line["description"], line["raw_ref"])
            if problems:
                results[index] = _result(
                    "needs_review", "reference_conflict",
                    "Reference matches, but " + "; ".join(p["message"] for p in problems),
                    line["id"], candidates=ids, amount_difference=difference,
                    days=days, score=score, problems=problems)
            else:
                matched.add(same[0].payment_id)
                note = (f"; the Rs {difference:.2f} difference is within tolerance"
                        if difference else "; amount equals the estimate")
                results[index] = _result(
                    "matched", "exact_reference",
                    f"Reference is identical and debit is {days} days after "
                    f"initiation{note}",
                    line["id"], same[0].payment_id, amount_difference=difference,
                    days=days, score=score)
            named.update(ids)
            continue
        else:
            open_lines.append(index)
            continue
        results[index] = _result(
            "needs_review", method, review, line["id"], candidates=ids,
            problems=found_problems)
        named.update(ids)

    # Pass 2: amount, date and supplier name. Collect all candidates first,
    # so that two lines competing for one payment are both sent to review.
    candidates = {}
    for index in open_lines:
        line = lines[index]
        found = []
        for p in payments:
            if p.payment_id in matched or p.status not in CAN_MATCH:
                continue
            difference, days = _compare(line, p)
            if difference is None or days is None:
                continue
            limit = max(settings.amount_tolerance_inr,
                        p.expected_debit_inr * settings.review_amount_rate)
            if abs(difference) > limit or not 0 <= days <= settings.max_days_after_initiation:
                continue
            score = name_score(p.supplier_name, line["description"], line["raw_ref"])
            if score is not None and score < settings.min_name_score:
                continue
            found.append((p, difference, days, score))
        candidates[index] = found
    demand = Counter(c[0].payment_id for found in candidates.values() for c in found)
    flagged = set(named)  # already in question because of a reference

    for index, found in candidates.items():
        line = lines[index]
        unknown = "Reference is not on any payment. " if line["ref"] else ""
        no_ref = (problem("REFERENCE_NOT_ON_PAYMENT", "reference is not on any payment", "reference")
                  if line["ref"] else
                  problem("REFERENCE_MISSING", "the bank line has no reference", "reference"))
        if not found:
            results[index] = _result(
                "unmatched_bank_transaction", "none",
                unknown + "No payment fits on amount, date and supplier name",
                line["id"], problems=[no_ref])
            continue
        ids = [c[0].payment_id for c in found]
        named.update(ids)
        p, difference, days, score = found[0]
        only_one = len(found) == 1 and demand[p.payment_id] == 1
        clean = p.payment_id not in flagged
        if (settings.auto_match_without_reference and only_one and clean and not line["ref"]
                and score is not None
                and abs(difference) <= _tolerance(p.expected_debit_inr, settings)):
            matched.add(p.payment_id)
            results[index] = _result(
                "matched", "amount_date_name",
                f"No reference. Only candidate: amount differs by Rs {difference:.2f}, "
                f"{days} days after initiation, name score {score}",
                line["id"], p.payment_id, amount_difference=difference,
                days=days, score=score)
        elif only_one:
            name_note = "no name to compare" if score is None else f"name score {score}"
            results[index] = _result(
                "needs_review", "suggestion",
                f"{unknown}Possible payment (amount differs by Rs {difference:.2f}, "
                f"{days} days after initiation, {name_note}). A person must confirm",
                line["id"], candidates=ids, amount_difference=difference,
                days=days, score=score,
                problems=[no_ref] + ([problem(
                    "AMOUNT_MISMATCH", "amount is outside tolerance", "debit_inr")]
                    if abs(difference) > _tolerance(p.expected_debit_inr, settings) else []))
        else:
            results[index] = _result(
                "needs_review", "ambiguous",
                unknown + "Several payments or bank lines fit equally; not choosing one",
                line["id"], candidates=ids,
                problems=[no_ref, problem(
                    "AMBIGUOUS_CANDIDATES", "several payments or bank lines fit", "payment_id")])

    for p in payments:
        if (p.status in EXPECTS_DEBIT and p.payment_id not in matched
                and p.payment_id not in named):
            results.append(_result(
                "unmatched_payment", "none",
                f"Payment is {p.status}, but no bank line fits it",
                payment_id=p.payment_id))
    return results
