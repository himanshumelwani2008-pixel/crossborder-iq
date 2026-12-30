"""International payment cost engine for CrossBorder IQ (Backend A, Module 1).

Calculates the true cost of paying a foreign-currency invoice from INR
through each payment route, and ranks the routes from cheapest to most
expensive.

Approved formula (all rates are decimals, so 1% = Decimal("0.01")):

    A = invoice amount (invoice currency)
    r = mid-market rate (INR per 1 unit of invoice currency)
    m = FX markup,  p = percentage fee,  t = tax rate on fees
    F = fixed fee,  I = intermediary charge (both in invoice currency)

    FX markup cost (INR)   = A × r × m
    Percentage fee         = A × p
    Cost (INR)             = A × r × m + (1 + t) × r × (F + I + p × A)
    True cost percentage   = Cost / (A × r) × 100
    Total rupee outlay     = A × r + Cost

The engine moves no money and fetches no data. Provider configurations
and the mid-market rate are passed in by the caller; all providers in
CrossBorder IQ are synthetic.
"""

from __future__ import annotations

import re
from decimal import (
    ROUND_HALF_EVEN,
    ROUND_HALF_UP,
    Context,
    Decimal,
    DecimalException,
    DivisionByZero,
    InvalidOperation,
    Overflow,
    localcontext,
)
from typing import Optional, Sequence

from backend.cost_models import CostComparison, CostQuote, Invoice, ProviderConfig

__all__ = [
    "BASE_CURRENCY",
    "validate_invoice",
    "validate_provider",
    "validate_exchange_rate",
    "validate_tax_rate",
    "calculate_fx_markup_cost",
    "calculate_true_cost_percentage",
    "calculate_payment_cost",
    "compare_routes",
]

BASE_CURRENCY = "INR"

# Constants are immutable values, not shared mutable state.
_CURRENCY_CODE = re.compile(r"[A-Z]{3}")
_MONEY_PLACES = Decimal("0.01")
_PERCENT_PLACES = Decimal("0.0001")
_ONE = Decimal("1")
_HUNDRED = Decimal("100")
# Working precision: every calculation uses 50 significant digits. Each
# function runs in a copy of the engine's own Decimal context below, which is
# built from scratch rather than copied from the caller, so the caller's own
# Decimal settings (precision, rounding, traps, exponent limits) are never
# changed or used. Any intermediate result that needs more than 50
# significant digits is rounded at the 50th digit. Divisions, such as the
# true cost percentage, are calculated to 50 significant digits before their
# final rounding. See "Working precision" in docs/cost_engine.md.
_PRECISION = 50
_ENGINE_CONTEXT = Context(
    prec=_PRECISION,
    rounding=ROUND_HALF_EVEN,  # Decimal's standard default, used only at the 50th digit
    Emin=-999999,  # Decimal's standard default exponent limits
    Emax=999999,
    capitals=1,
    clamp=0,
    flags=[],
    traps=[InvalidOperation, DivisionByZero, Overflow],  # Decimal's standard traps
)


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------


def _check_decimal(value: object, name: str) -> Decimal:
    """Return ``value`` if it is a finite Decimal, else raise ValueError."""
    if value is None:
        raise ValueError(f"{name} is missing.")
    if not isinstance(value, Decimal):
        raise ValueError(
            f"{name} must be a Decimal (for example Decimal('83.00')), "
            f"got {type(value).__name__}."
        )
    if not value.is_finite():
        raise ValueError(f"{name} must be a finite number, got {value}.")
    return value


def _check_currency_code(code: object, name: str) -> str:
    """Return ``code`` if it is a three-letter uppercase code such as 'USD'."""
    if not isinstance(code, str) or not _CURRENCY_CODE.fullmatch(code):
        raise ValueError(
            f"{name} must be a three-letter uppercase currency code such as "
            f"'USD', got {code!r}."
        )
    return code


def validate_invoice(invoice: Invoice) -> None:
    """Check that an invoice can be priced.

    Rules:
        * ``invoice_id`` is not empty.
        * ``amount`` is a Decimal greater than zero.
        * ``currency`` is a three-letter uppercase code and is not INR.
        * ``base_currency`` is INR.

    Raises:
        ValueError: If any rule is broken. The message says which one.
    """
    if not isinstance(invoice, Invoice):
        raise ValueError("invoice must be an Invoice object.")
    if not invoice.invoice_id.strip():
        raise ValueError("invoice_id must not be empty.")

    amount = _check_decimal(invoice.amount, "Invoice amount")
    if amount <= 0:
        raise ValueError(f"Invoice amount must be greater than zero, got {amount}.")

    _check_currency_code(invoice.currency, "Invoice currency")
    _check_currency_code(invoice.base_currency, "Base currency")
    if invoice.base_currency != BASE_CURRENCY:
        raise ValueError(
            f"Base currency must be {BASE_CURRENCY}, got {invoice.base_currency!r}."
        )
    if invoice.currency == BASE_CURRENCY:
        raise ValueError(
            "Invoice currency must be a foreign currency, not INR: "
            "an INR invoice needs no international payment."
        )


def validate_provider(provider: ProviderConfig, invoice_currency: str) -> None:
    """Check that a provider configuration is usable for an invoice.

    ``invoice_currency`` is needed because, in this version of the formula,
    the provider's fixed and intermediary fees must be in the invoice
    currency.

    Rules:
        * ``provider_name`` is not empty.
        * ``fx_markup`` and ``percentage_fee`` are at least 0 and below 1.
          (A value of 1 or more means 100% or more, which almost always
          means a whole percentage such as 1 was given instead of 0.01.)
        * ``fixed_fee`` and ``intermediary_fee`` are at least 0.
        * ``fee_currency`` is a valid code equal to ``invoice_currency``.

    Raises:
        ValueError: If any rule is broken. The message says which one.
    """
    if not isinstance(provider, ProviderConfig):
        raise ValueError("provider must be a ProviderConfig object.")
    name = provider.provider_name.strip()
    if not name:
        raise ValueError("provider_name must not be empty.")

    for field_name in ("fx_markup", "percentage_fee"):
        rate = _check_decimal(getattr(provider, field_name), f"{name}: {field_name}")
        if rate < 0:
            raise ValueError(f"{name}: {field_name} cannot be negative, got {rate}.")
        if rate >= _ONE:
            raise ValueError(
                f"{name}: {field_name} must be a decimal below 1 "
                f"(for example Decimal('0.01') for 1%), got {rate}."
            )

    for field_name in ("fixed_fee", "intermediary_fee"):
        fee = _check_decimal(getattr(provider, field_name), f"{name}: {field_name}")
        if fee < 0:
            raise ValueError(f"{name}: {field_name} cannot be negative, got {fee}.")

    _check_currency_code(provider.fee_currency, f"{name}: fee_currency")
    if provider.fee_currency != invoice_currency:
        raise ValueError(
            f"{name}: fee_currency {provider.fee_currency!r} must match the "
            f"invoice currency {invoice_currency!r}. Fees in other currencies "
            f"are not supported by the current formula."
        )


def validate_exchange_rate(mid_market_rate: Optional[Decimal]) -> None:
    """Check that the mid-market rate is a Decimal greater than zero.

    The rate is INR per one unit of the invoice currency, for example
    ``Decimal("83")`` for USD. The engine never guesses a missing rate.

    Raises:
        ValueError: If the rate is missing, not a Decimal, or not positive.
    """
    rate = _check_decimal(mid_market_rate, "Mid-market exchange rate")
    if rate <= 0:
        raise ValueError(
            f"Mid-market exchange rate must be greater than zero, got {rate}."
        )


def validate_tax_rate(tax_rate: Optional[Decimal]) -> None:
    """Check that the tax rate is a Decimal from 0 to 1 (0% to 100%).

    Example: 18% is ``Decimal("0.18")``.

    Raises:
        ValueError: If the tax rate is missing, not a Decimal, or out of range.
    """
    rate = _check_decimal(tax_rate, "Tax rate")
    if rate < 0 or rate > _ONE:
        raise ValueError(
            f"Tax rate must be a decimal from 0 to 1 "
            f"(for example Decimal('0.18') for 18%), got {rate}."
        )


# ---------------------------------------------------------------------------
# Calculation
# ---------------------------------------------------------------------------


def _without_negative_zero(value: Decimal) -> Decimal:
    """Return ``value``, turning a negative zero such as -0.00 into 0.00."""
    return value.copy_abs() if value.is_zero() else value


def _round_money(value: Decimal) -> Decimal:
    """Round an INR amount to 2 decimal places, halves rounded up."""
    with localcontext(_ENGINE_CONTEXT):
        rounded = value.quantize(_MONEY_PLACES, rounding=ROUND_HALF_UP)
    return _without_negative_zero(rounded)


def _round_percent(value: Decimal) -> Decimal:
    """Round a percentage to 4 decimal places, halves rounded up."""
    with localcontext(_ENGINE_CONTEXT):
        rounded = value.quantize(_PERCENT_PLACES, rounding=ROUND_HALF_UP)
    return _without_negative_zero(rounded)


def _too_large_error(error: DecimalException) -> ValueError:
    """Turn a Decimal arithmetic error into a clear ValueError."""
    return ValueError(
        "Cannot calculate the cost: the amount, exchange rate or fees are too "
        f"large to calculate exactly within {_PRECISION} significant digits "
        f"({type(error).__name__})."
    )


def calculate_fx_markup_cost(
    amount: Decimal, mid_market_rate: Decimal, fx_markup: Decimal
) -> Decimal:
    """Return the unrounded FX markup cost in INR: ``A × r × m``.

    Inputs are not validated here; ``calculate_payment_cost`` validates
    them first.

    Raises:
        ValueError: If the result is too large to calculate.
    """
    try:
        with localcontext(_ENGINE_CONTEXT):
            return amount * mid_market_rate * fx_markup
    except DecimalException as error:
        raise _too_large_error(error) from None


def calculate_true_cost_percentage(
    total_additional_cost_inr: Decimal,
    invoice_amount: Decimal,
    mid_market_rate: Decimal,
) -> Decimal:
    """Return the true cost percentage, ``Cost / (A × r) × 100``, to 4 places.

    Pass the unrounded cost for the most accurate result. The division is
    done at 50 significant digits, then rounded to 4 decimal places.

    Raises:
        ValueError: If the invoice value ``A × r`` is not greater than zero,
            or the numbers are too large to calculate.
    """
    try:
        with localcontext(_ENGINE_CONTEXT):
            invoice_value_inr = invoice_amount * mid_market_rate
            if invoice_value_inr <= 0:
                raise ValueError(
                    "Cannot calculate a true cost percentage: invoice amount and "
                    "exchange rate must both be greater than zero."
                )
            return _round_percent(total_additional_cost_inr / invoice_value_inr * _HUNDRED)
    except DecimalException as error:
        raise _too_large_error(error) from None


def calculate_payment_cost(
    invoice: Invoice,
    provider: ProviderConfig,
    mid_market_rate: Decimal,
    tax_rate: Decimal,
) -> CostQuote:
    """Validate the inputs and return the full cost breakdown for one provider.

    Every part is calculated unrounded first, at 50 significant digits
    of working precision. Each output value is then rounded once, from its
    unrounded result: INR to 2 places and the percentage to 4 places, both
    with ROUND_HALF_UP.

    Args:
        invoice: The invoice to pay.
        provider: The provider's fee configuration.
        mid_market_rate: INR per one unit of the invoice currency.
        tax_rate: Tax on the fixed, percentage and intermediary fees,
            as a decimal (18% = Decimal("0.18")).

    Raises:
        ValueError: If any input is invalid, or the numbers are too large
            to calculate within 50 significant digits.
    """
    validate_invoice(invoice)
    validate_exchange_rate(mid_market_rate)
    validate_tax_rate(tax_rate)
    validate_provider(provider, invoice.currency)
    quote, _unrounded_cost = _build_quote(invoice, provider, mid_market_rate, tax_rate)
    return quote


def _build_quote(
    invoice: Invoice,
    provider: ProviderConfig,
    mid_market_rate: Decimal,
    tax_rate: Decimal,
) -> tuple[CostQuote, Decimal]:
    """Calculate one quote from already-validated inputs.

    Returns the rounded ``CostQuote`` and the unrounded total additional
    cost (at 50 significant digits of working precision). ``compare_routes`` ranks on the unrounded cost, so two providers
    whose costs differ by less than a paisa are still ordered correctly.

    Raises:
        ValueError: If the numbers are too large to calculate. Both public
            entry points (``calculate_payment_cost`` and ``compare_routes``)
            call this, so neither lets a Decimal error escape.
    """
    try:
        return _calculate_quote(invoice, provider, mid_market_rate, tax_rate)
    except DecimalException as error:
        raise _too_large_error(error) from None


def _calculate_quote(
    invoice: Invoice,
    provider: ProviderConfig,
    mid_market_rate: Decimal,
    tax_rate: Decimal,
) -> tuple[CostQuote, Decimal]:
    """The calculation behind ``_build_quote``; may raise Decimal errors."""
    a = invoice.amount
    r = mid_market_rate

    with localcontext(_ENGINE_CONTEXT):
        fx_markup_cost = calculate_fx_markup_cost(a, r, provider.fx_markup)
        percentage_fee = a * provider.percentage_fee  # in invoice currency

        fixed_fee_inr = provider.fixed_fee * r
        percentage_fee_inr = percentage_fee * r
        intermediary_fee_inr = provider.intermediary_fee * r
        fees_before_tax_inr = fixed_fee_inr + percentage_fee_inr + intermediary_fee_inr

        tax_amount_inr = tax_rate * fees_before_tax_inr
        total_fee_cost_inr = fees_before_tax_inr + tax_amount_inr
        total_additional_cost = fx_markup_cost + total_fee_cost_inr
        total_rupee_outlay = a * r + total_additional_cost

        true_cost_percentage = calculate_true_cost_percentage(
            total_additional_cost, a, r
        )

    quote = CostQuote(
        provider_name=provider.provider_name.strip(),
        invoice_amount=a,
        invoice_currency=invoice.currency,
        mid_market_rate=r,
        fx_markup_cost_inr=_round_money(fx_markup_cost),
        fixed_fee_inr=_round_money(fixed_fee_inr),
        percentage_fee_inr=_round_money(percentage_fee_inr),
        intermediary_fee_inr=_round_money(intermediary_fee_inr),
        tax_amount_inr=_round_money(tax_amount_inr),
        total_fee_cost_inr=_round_money(total_fee_cost_inr),
        total_additional_cost_inr=_round_money(total_additional_cost),
        total_rupee_outlay=_round_money(total_rupee_outlay),
        true_cost_percentage=true_cost_percentage,
        provider_id=provider.provider_id,  # identity only: copied unchanged, never used in the cost
    )
    return quote, total_additional_cost


def _check_unique_names(providers: Sequence[ProviderConfig]) -> None:
    """Raise ValueError if two providers share a name (ignoring case and spaces)."""
    seen: set[str] = set()
    for provider in providers:
        key = provider.provider_name.strip().casefold()
        if key in seen:
            raise ValueError(
                f"Duplicate provider name: {provider.provider_name.strip()!r}. "
                f"Each provider must have a unique name."
            )
        seen.add(key)


def compare_routes(
    invoice: Invoice,
    providers: Sequence[ProviderConfig],
    mid_market_rate: Decimal,
    tax_rate: Decimal,
) -> CostComparison:
    """Price an invoice with every provider and rank them cheapest first.

    Ranking order:
        1. Lowest unrounded total additional cost. Ranking uses the
           unrounded value, so a provider that is cheaper by less than a
           paisa still ranks first even if both show the same rounded cost.
        2. If the unrounded costs are equal, provider name in alphabetical
           order (ignoring case), so the result never depends on input
           order.

    Args:
        invoice: The invoice to pay.
        providers: One or more provider configurations with unique names.
        mid_market_rate: INR per one unit of the invoice currency.
        tax_rate: Tax on fees as a decimal (18% = Decimal("0.18")).

    Returns:
        A CostComparison whose ``quotes`` are ordered cheapest first.

    Raises:
        ValueError: If any input is invalid, the provider list is empty,
            two providers share a name, or the numbers are too large to
            calculate within 50 significant digits.
    """
    validate_invoice(invoice)
    validate_exchange_rate(mid_market_rate)
    validate_tax_rate(tax_rate)

    if isinstance(providers, (str, bytes)) or not isinstance(providers, Sequence):
        raise ValueError("providers must be a list of ProviderConfig objects.")
    if not providers:
        raise ValueError("At least one provider configuration is required.")
    for provider in providers:
        validate_provider(provider, invoice.currency)
    _check_unique_names(providers)

    # Each provider has already been validated above.
    priced = [
        _build_quote(invoice, provider, mid_market_rate, tax_rate)
        for provider in providers
    ]
    priced.sort(
        key=lambda item: (
            item[1],  # unrounded total additional cost
            item[0].provider_name.casefold(),
            item[0].provider_name,
        )
    )
    ranked = tuple(quote for quote, _unrounded_cost in priced)

    return CostComparison(
        invoice_id=invoice.invoice_id,
        exchange_rate=mid_market_rate,
        currency=invoice.currency,
        quotes=ranked,
        cheapest_provider=ranked[0].provider_name,
        most_expensive_provider=ranked[-1].provider_name,
    )
