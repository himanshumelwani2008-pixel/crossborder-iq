"""Synthetic provider fee configurations for the cost engine (Backend A).

This is the single place that defines the fee configuration of each
payment route (Bank Wire, Provider A, Provider B, Provider C) for each
supported invoice currency. Backend C gets the providers for an invoice
with one call and passes them unchanged to ``compare_routes``::

    from backend.provider_configs import get_provider_configs

    providers = get_provider_configs(invoice.currency)   # e.g. "EUR"

**Synthetic data.** All providers and fees here are made-up assumptions
for the CrossBorder IQ hackathon prototype. They are not verified prices
of any real bank or payment provider. For this prototype the same numbers
are used in every currency (for example a fixed fee of 15 means USD 15 for
USD, EUR 15 for EUR, GBP 15 for GBP and SGD 15 for SGD). Real providers do
not charge identical nominal amounts in different currencies; replace
these values with verified, currency-specific data before any real use.

**No currency conversion.** ``fixed_fee`` and ``intermediary_fee`` are
stated directly in the configuration's currency (``fee_currency``). They
are never converted from another currency. The cost engine converts all
amounts to INR with the caller's mid-market rate.

Fee meanings (all rates are decimals, so 1% = ``Decimal("0.01")``):

* ``fx_markup``: markup on the mid-market exchange rate.
* ``fixed_fee``: flat charge per payment, in the invoice currency.
* ``percentage_fee``: share of the invoice amount.
* ``intermediary_fee``: intermediary bank charge, in the invoice currency.
* ``fee_currency``: currency of ``fixed_fee`` and ``intermediary_fee``;
  always equal to the requested invoice currency.
"""

from __future__ import annotations

import re
from decimal import Decimal

from backend.cost_models import ProviderConfig

__all__ = ["SUPPORTED_CURRENCIES", "get_provider_configs"]

_CURRENCY_CODE = re.compile(r"[A-Z]{3}")

# (provider name, fx_markup, fixed_fee, percentage_fee, intermediary_fee).
# Values are Decimal strings; fixed_fee and intermediary_fee are amounts in
# the currency of the table they appear in. Each currency has its own
# explicit entries so that one currency can be changed without affecting
# the others.
_FeeRow = tuple[str, str, str, str, str]

_SYNTHETIC_FEES: dict[str, tuple[_FeeRow, ...]] = {
    "USD": (
        ("Bank Wire", "0.012", "15", "0.001", "25"),
        ("Provider A", "0.001", "2", "0.01", "0"),
        ("Provider B", "0.002", "70", "0.0005", "0"),
        ("Provider C", "0.006", "10", "0.003", "0"),
    ),
    # EUR, GBP, SGD: prototype assumption only. The USD numbers are reused
    # as amounts in each currency; they are NOT converted from USD and are
    # not real prices.
    "EUR": (
        ("Bank Wire", "0.012", "15", "0.001", "25"),
        ("Provider A", "0.001", "2", "0.01", "0"),
        ("Provider B", "0.002", "70", "0.0005", "0"),
        ("Provider C", "0.006", "10", "0.003", "0"),
    ),
    "GBP": (
        ("Bank Wire", "0.012", "15", "0.001", "25"),
        ("Provider A", "0.001", "2", "0.01", "0"),
        ("Provider B", "0.002", "70", "0.0005", "0"),
        ("Provider C", "0.006", "10", "0.003", "0"),
    ),
    "SGD": (
        ("Bank Wire", "0.012", "15", "0.001", "25"),
        ("Provider A", "0.001", "2", "0.01", "0"),
        ("Provider B", "0.002", "70", "0.0005", "0"),
        ("Provider C", "0.006", "10", "0.003", "0"),
    ),
}

#: Invoice currencies that have provider configurations.
SUPPORTED_CURRENCIES: tuple[str, ...] = tuple(_SYNTHETIC_FEES)


def get_provider_configs(currency: str) -> list[ProviderConfig]:
    """Return the four synthetic provider configurations for ``currency``.

    Every returned ``ProviderConfig`` has ``fee_currency == currency``, so
    it passes the cost engine's fee-currency check for an invoice in that
    currency. A new list of new objects is returned on every call.

    Args:
        currency: Invoice currency as a three-letter uppercase code:
            ``"USD"``, ``"EUR"``, ``"GBP"`` or ``"SGD"``.

    Returns:
        Bank Wire, Provider A, Provider B and Provider C, in that order.

    Raises:
        ValueError: If ``currency`` is not a three-letter uppercase code
            (for example ``"usd"``), or is not supported (for example
            ``"JPY"``).
    """
    if not isinstance(currency, str) or not _CURRENCY_CODE.fullmatch(currency):
        raise ValueError(
            "currency must be a three-letter uppercase currency code such as "
            f"'USD', got {currency!r}."
        )
    rows = _SYNTHETIC_FEES.get(currency)
    if rows is None:
        raise ValueError(
            f"No provider configurations for currency {currency!r}. "
            f"Supported currencies: {', '.join(SUPPORTED_CURRENCIES)}."
        )
    return [
        ProviderConfig(
            provider_name=name,
            fx_markup=Decimal(fx_markup),
            fixed_fee=Decimal(fixed_fee),
            percentage_fee=Decimal(percentage_fee),
            intermediary_fee=Decimal(intermediary_fee),
            fee_currency=currency,
        )
        for name, fx_markup, fixed_fee, percentage_fee, intermediary_fee in rows
    ]
