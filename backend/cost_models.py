"""Data models for the CrossBorder IQ cost engine (Backend A, Module 1).

These classes only hold data. They check that each field has the right
*type* (for example, money must be a ``Decimal``, never a ``float``), so a
wrong type is caught as soon as an object is built.

Business rules (positive amounts, valid currency codes, matching fee
currency, and so on) are checked in ``backend.cost_engine`` by
``validate_invoice`` and ``validate_provider``. No calculations live here.

All providers and fees used with these models in CrossBorder IQ are
synthetic hackathon data, not real-world pricing.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Optional


def _require_text(value: object, field_name: str) -> None:
    """Raise ValueError unless ``value`` is a string."""
    if not isinstance(value, str):
        raise ValueError(
            f"{field_name} must be text (str), got {type(value).__name__}."
        )


def _require_optional_text(value: object, field_name: str) -> None:
    """Raise ValueError unless ``value`` is None or a string."""
    if value is not None:
        _require_text(value, field_name)


def _require_decimal(value: object, field_name: str) -> None:
    """Raise ValueError unless ``value`` is a finite Decimal.

    Floats are rejected on purpose: values such as 0.1 cannot be stored
    exactly as floats, which causes small money errors.
    """
    if not isinstance(value, Decimal):
        raise ValueError(
            f"{field_name} must be a Decimal (for example Decimal('0.01')), "
            f"got {type(value).__name__}."
        )
    if not value.is_finite():
        raise ValueError(f"{field_name} must be a finite number, got {value}.")


@dataclass(frozen=True)
class Invoice:
    """An invoice from a foreign supplier that an Indian business must pay.

    Attributes:
        invoice_id: Identifier of the invoice, for example ``"INV001"``.
        amount: Invoice amount in the foreign currency (``A`` in the formula).
        currency: Three-letter code of the invoice currency, for example ``"USD"``.
        base_currency: Currency the payer pays from. Must be ``"INR"``.
    """

    invoice_id: str
    amount: Decimal
    currency: str
    base_currency: str = "INR"

    def __post_init__(self) -> None:
        _require_text(self.invoice_id, "invoice_id")
        _require_decimal(self.amount, "amount")
        _require_text(self.currency, "currency")
        _require_text(self.base_currency, "base_currency")


@dataclass(frozen=True)
class ProviderConfig:
    """Fee structure of one payment route (synthetic data from the data teammate).

    Rates are decimals, not whole percentages: 1% is ``Decimal("0.01")``.

    Attributes:
        provider_name: Display name, for example ``"Provider A"``.
        fx_markup: FX markup on the mid-market rate (``m``).
        fixed_fee: Flat fee per payment, in ``fee_currency`` (``F``).
        percentage_fee: Fee as a share of the invoice amount (``p``).
        intermediary_fee: Intermediary bank charge, in ``fee_currency`` (``I``).
        fee_currency: Currency of ``fixed_fee`` and ``intermediary_fee``.
            Must equal the invoice currency in this version of the engine.
        provider_id: Canonical id from providers.json, for example
            ``"PROV_A"``, or None for a configuration built by hand.
            Optional and last, so existing callers are unaffected; it is
            copied unchanged into the ``CostQuote`` and never used in any
            calculation.
    """

    provider_name: str
    fx_markup: Decimal
    fixed_fee: Decimal
    percentage_fee: Decimal
    intermediary_fee: Decimal
    fee_currency: str
    provider_id: Optional[str] = None

    def __post_init__(self) -> None:
        _require_text(self.provider_name, "provider_name")
        _require_decimal(self.fx_markup, "fx_markup")
        _require_decimal(self.fixed_fee, "fixed_fee")
        _require_decimal(self.percentage_fee, "percentage_fee")
        _require_decimal(self.intermediary_fee, "intermediary_fee")
        _require_text(self.fee_currency, "fee_currency")
        _require_optional_text(self.provider_id, "provider_id")


@dataclass(frozen=True)
class CostQuote:
    """The full cost breakdown of paying one invoice through one provider.

    Every ``*_inr`` value is in Indian rupees, rounded to 2 decimal places.
    ``true_cost_percentage`` is rounded to 4 decimal places.

    Each value is rounded separately from its unrounded result, so the rounded
    parts can differ from the rounded total by a paisa (0.01).

    Attributes:
        provider_name: Name of the provider.
        invoice_amount: Invoice amount in the foreign currency.
        invoice_currency: Invoice currency code.
        mid_market_rate: INR per one unit of invoice currency.
        fx_markup_cost_inr: ``A × r × m``.
        fixed_fee_inr: ``F × r`` (before tax).
        percentage_fee_inr: ``p × A × r`` (before tax).
        intermediary_fee_inr: ``I × r`` (before tax).
        tax_amount_inr: ``t × r × (F + I + p × A)``.
        total_fee_cost_inr: Fees plus their tax, ``(1 + t) × r × (F + I + p × A)``.
        total_additional_cost_inr: FX markup cost plus total fee cost (``Cost``).
        total_rupee_outlay: ``A × r + Cost``, the rupees the payer spends in total.
        true_cost_percentage: ``Cost / (A × r) × 100``.
        provider_id: The provider's canonical id (``ProviderConfig.provider_id``),
            for example ``"PROV_A"``. Always set for quotes priced from
            providers.json (``get_provider_configs`` or
            ``quote_invoice_routes``); None only for a hand-built
            ``ProviderConfig`` without an id. Never trimmed or changed.
    """

    provider_name: str
    invoice_amount: Decimal
    invoice_currency: str
    mid_market_rate: Decimal
    fx_markup_cost_inr: Decimal
    fixed_fee_inr: Decimal
    percentage_fee_inr: Decimal
    intermediary_fee_inr: Decimal
    tax_amount_inr: Decimal
    total_fee_cost_inr: Decimal
    total_additional_cost_inr: Decimal
    total_rupee_outlay: Decimal
    true_cost_percentage: Decimal
    provider_id: Optional[str] = None


@dataclass(frozen=True)
class CostComparison:
    """All provider quotes for one invoice, ranked cheapest first.

    Attributes:
        invoice_id: Identifier of the invoice that was compared.
        exchange_rate: Mid-market rate used (INR per unit of ``currency``).
        currency: Invoice currency code.
        quotes: Quotes ordered from cheapest to most expensive.
        cheapest_provider: Name of the first quote.
        most_expensive_provider: Name of the last quote.
    """

    invoice_id: str
    exchange_rate: Decimal
    currency: str
    quotes: tuple[CostQuote, ...]
    cheapest_provider: str
    most_expensive_provider: str
