"""Matching bank-statement lines to payments (Backend B).

The statement has no payment_id, so matching uses the reference, then amount,
date and supplier name. A suggestion is never a confirmed match.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from decimal import Decimal
from functools import lru_cache
from typing import Optional

from backend.risk_records import BankLine, PaymentData


@lru_cache(maxsize=100_000)
def reference_key(text: Optional[str]) -> str:
    return "".join(c for c in (text or "").upper() if c.isalnum())


def amount_close(actual: Decimal, expected: Decimal, tolerance: Decimal) -> bool:
    return abs(actual - expected) <= max(Decimal("1"), expected * tolerance)


def name_in_description(name: Optional[str], description: str) -> bool:
    """True if the first two words of the supplier name appear."""
    words = (name or "").upper().split()[:2]
    present = set(description.upper().split())
    return bool(words) and all(word in present for word in words)


class BankIndex:
    """Statement lines indexed by reference and value date."""

    def __init__(self, lines: Iterable[BankLine], known_references: Iterable[str]) -> None:
        self.lines = tuple(lines)
        self.known = frozenset(reference_key(r) for r in known_references) - {""}
        self.by_reference: dict[str, list[BankLine]] = {}
        self.unclaimed: dict[int, list[BankLine]] = {}  # date ordinal -> lines
        for line in self.lines:
            key = reference_key(line.reference)
            if key:
                self.by_reference.setdefault(key, []).append(line)
            if key not in self.known:
                self.unclaimed.setdefault(line.value_date.toordinal(), []).append(line)
        dates = [line.value_date for line in self.lines]
        self.first = min(dates) if dates else None
        self.last = max(dates) if dates else None

    def candidates(self, payment: PaymentData, tolerance: Decimal, days: int) -> list[BankLine]:
        """Lines no payment's reference claims, close in amount and date."""
        if payment.total_debit_inr is None or payment.sent_at is None:
            return []
        start = payment.sent_at.date().toordinal()
        return [
            line for day in range(start, start + days + 1)
            for line in self.unclaimed.get(day, ())
            if line.currency == "INR"
            and amount_close(line.debit_inr, payment.total_debit_inr, tolerance)
        ]


@dataclass(frozen=True)
class MatchResult:
    line_id: str
    payment_id: Optional[str]
    status: str  # "matched", "suggested", "needs_review" or "unmatched"
    reason: str


def match_statement(
    lines: tuple[BankLine, ...],
    payments: tuple[PaymentData, ...],
    supplier_names: Mapping[str, str],
    matched_tolerance: Decimal = Decimal("0.0025"),
    suggest_tolerance: Decimal = Decimal("0.02"),
    review_tolerance: Decimal = Decimal("0.07"),
    days: int = 7,
) -> tuple[MatchResult, ...]:
    """One result per line, in statement order. Each payment is used once."""
    by_reference: dict[str, list[PaymentData]] = {}
    for payment in payments:
        by_reference.setdefault(reference_key(payment.reference), []).append(payment)
    by_reference.pop("", None)
    index = BankIndex(lines, by_reference)
    results: dict[str, MatchResult] = {}
    used: set[str] = set()

    for key, group in index.by_reference.items():
        owners = by_reference.get(key, [])
        if not owners:
            continue
        for line in group:
            if len(owners) > 1 or len(group) > 1:
                results[line.line_id] = MatchResult(
                    line.line_id, owners[0].payment_id, "needs_review",
                    "The reference is shared by several records.")
            else:
                expected = owners[0].total_debit_inr
                ok = expected is not None and amount_close(line.debit_inr, expected, matched_tolerance)
                results[line.line_id] = MatchResult(
                    line.line_id, owners[0].payment_id, "matched" if ok else "needs_review",
                    "Reference and amount agree." if ok else "Reference agrees, amount does not.")
        used.update(p.payment_id for p in owners)

    # Lines without a usable reference: closest amounts are assigned first.
    pairs: list[tuple[Decimal, str, str, BankLine]] = []
    for payment in payments:
        if payment.payment_id in used:
            continue
        for line in index.candidates(payment, review_tolerance, days):
            if name_in_description(supplier_names.get(payment.supplier_id), line.description):
                difference = abs(line.debit_inr / payment.total_debit_inr - 1)  # type: ignore[operator]
                pairs.append((difference, line.line_id, payment.payment_id, line))
    for difference, line_id, payment_id, _line in sorted(pairs, key=lambda x: x[:3]):
        if line_id in results or payment_id in used:
            continue
        close = difference <= suggest_tolerance
        results[line_id] = MatchResult(
            line_id, payment_id, "suggested" if close else "needs_review",
            "No reference; amount, date and supplier name suggest this payment.")
        used.add(payment_id)

    return tuple(
        results.get(line.line_id, MatchResult(
            line.line_id, None, "unmatched", "No supporting payment found."))
        for line in lines)
