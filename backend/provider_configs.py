"""Provider configurations for the cost engine, built from canonical pricing.

Pipeline::

    providers.json  ->  load_canonical_pricing()  ->  get_provider_configs()  ->  compare_routes()
    (canonical, USD)    (validated, unchanged)        (fees in invoice currency)   (unchanged engine)

**Single source of truth.** Provider prices are defined only in the
canonical file ``crossborder-iq-data/07_synthetic_demo_data/providers.json``
(``DEFAULT_PROVIDERS_PATH``). Backend A owns this pricing; this module holds
no fee values of its own. The file's fixed and intermediary fees are in
**USD** (``fixed_fee_usd``, ``intermediary_charge_usd``).

**Currency conversion.** The cost engine needs ``fixed_fee`` and
``intermediary_fee`` in the invoice currency. For a non-USD invoice they
are converted from USD with::

    fee_in_invoice_currency = fee_usd × (usd_inr_rate / invoice_inr_rate)

where both rates are **INR per one unit** of the named currency (for
example ``usd_inr_rate = Decimal("83")`` means ₹83 per USD). Only those two
fees are converted: ``fx_markup`` and ``percentage_fee`` are rates, not
amounts, and are passed through unchanged. USD invoices need no conversion.
Converted fees are not rounded (50 significant digits); the cost engine
rounds each INR result once, as usual.

**Supported is not the same as enabled, and nothing is Data-approved.**
``SUPPORTED_CURRENCIES`` lists the currencies the conversion handles (eight).
Provider pricing is produced only for ``PRICING_ENABLED_CURRENCIES``: USD,
EUR and JPY. **No currency has explicit written Data-team pricing approval.**
USD and JPY keep the project's existing supported behaviour; EUR pricing is
enabled, but EUR quotes need an approved EUR rate with the same observation
date as the rest of the snapshot, which the caller must supply. GBP and SGD
are disabled until explicit Data-team confirmation; AED, AUD and CAD until
explicit written Data-team approval. ``get_provider_configs`` refuses every
disabled currency with a ``ValueError``.

``pricing_approval(currency)`` reports that status. None of its values means
"approved": there is deliberately no such value, so no caller can treat a
quote as Data-approved. The Data team's 500 historical synthetic payments
match this calculation, which shows the arithmetic is consistent; it is not
an approval. Enabling a currency is a change to these constants, made by
Backend A after explicit Data-team confirmation, nowhere else.

**Ownership.** The Data team owns provider identity (``provider_id``,
``name``) and the seed records; Backend A owns the pricing logic, the
pricing values and this pricing policy. Other layers must call
``pricing_approval`` or ``quote_invoice_routes`` rather than keep their own
list. This module never renames, re-ids or adds providers.

**Synthetic data.** All providers and fees are made-up prototype values,
not real provider pricing. Exchange rates are inputs from the
Data/integration layer: nothing here fetches rates or calls any external
service.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from decimal import (
    ROUND_HALF_EVEN,
    Context,
    Decimal,
    DivisionByZero,
    InvalidOperation,
    Overflow,
    localcontext,
)
from pathlib import Path
from typing import Optional, Union

from backend.cost_models import ProviderConfig

__all__ = [
    "DEFAULT_PROVIDERS_PATH",
    "SUPPORTED_CURRENCIES",
    "PRICING_ENABLED_CURRENCIES",
    "PENDING_DATA_CONFIRMATION_CURRENCIES",
    "PENDING_WRITTEN_APPROVAL_CURRENCIES",
    "PROJECT_SUPPORTED_UNCONFIRMED",
    "PENDING_DATA_CONFIRMATION",
    "PENDING_WRITTEN_APPROVAL",
    "UNSUPPORTED",
    "pricing_approval",
    "CANONICAL_FEE_CURRENCY",
    "CanonicalProvider",
    "CanonicalPricing",
    "load_canonical_pricing",
    "get_canonical_provider",
    "convert_usd_fee",
    "pricing_not_approved_message",
    "get_provider_configs",
]

#: The canonical provider pricing file (repository-relative location).
DEFAULT_PROVIDERS_PATH = (
    Path(__file__).resolve().parent.parent
    / "crossborder-iq-data"
    / "07_synthetic_demo_data"
    / "providers.json"
)

#: Invoice currencies that get_provider_configs supports.
SUPPORTED_CURRENCIES: tuple[str, ...] = (
    "USD", "EUR", "GBP", "SGD", "JPY", "AED", "AUD", "CAD",
)

#: Invoice currencies whose provider pricing is produced. A project decision,
#: NOT Data-team approval: USD and JPY keep existing supported behaviour; EUR
#: pricing is enabled but EUR quotes need an approved, matching EUR rate.
PRICING_ENABLED_CURRENCIES: tuple[str, ...] = ("USD", "EUR", "JPY")
#: Disabled until explicit Data-team pricing confirmation.
PENDING_DATA_CONFIRMATION_CURRENCIES: tuple[str, ...] = ("GBP", "SGD")
#: Disabled until explicit written Data-team approval.
PENDING_WRITTEN_APPROVAL_CURRENCIES: tuple[str, ...] = ("AED", "AUD", "CAD")

#: ``pricing_approval`` values. None of them means Data-team approval.
PROJECT_SUPPORTED_UNCONFIRMED = "project_supported_unconfirmed"
PENDING_DATA_CONFIRMATION = "pending_data_confirmation"
PENDING_WRITTEN_APPROVAL = "pending_written_approval"
UNSUPPORTED = "unsupported"


def pricing_approval(currency: str) -> str:
    """Backend A's pricing status for ``currency``. Never an approval.

    Returns:
        ``"project_supported_unconfirmed"`` (USD, EUR, JPY): pricing is
        produced by project decision; the Data team has not approved it.
        ``"pending_data_confirmation"`` (GBP, SGD) and
        ``"pending_written_approval"`` (AED, AUD, CAD): no pricing is
        produced. ``"unsupported"`` for any other code.
    """
    if currency in PRICING_ENABLED_CURRENCIES:
        return PROJECT_SUPPORTED_UNCONFIRMED
    if currency in PENDING_DATA_CONFIRMATION_CURRENCIES:
        return PENDING_DATA_CONFIRMATION
    if currency in PENDING_WRITTEN_APPROVAL_CURRENCIES:
        return PENDING_WRITTEN_APPROVAL
    return UNSUPPORTED


#: The currency of the canonical fixed and intermediary fees.
CANONICAL_FEE_CURRENCY = "USD"

_CURRENCY_CODE = re.compile(r"[A-Z]{3}")
# A stable machine identifier: letters, digits, "_", "-" or "." with no spaces.
_PROVIDER_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*")
# Same working precision and standard settings as the cost engine.
_CONTEXT = Context(
    prec=50,
    rounding=ROUND_HALF_EVEN,
    Emin=-999999,
    Emax=999999,
    capitals=1,
    clamp=0,
    flags=[],
    traps=[InvalidOperation, DivisionByZero, Overflow],
)
_ONE = Decimal("1")


@dataclass(frozen=True)
class CanonicalProvider:
    """One provider's pricing exactly as stated in providers.json (USD fees).

    Attributes:
        provider_id: Stable identifier, for example ``"PROV_A"``.
        provider_name: Display name, for example ``"Provider A"``.
        fx_markup: Decimal markup on the mid-market rate (0.006 = 0.6%).
        fixed_fee_usd: Flat fee per payment, in USD.
        percentage_fee: Decimal share of the invoice amount (0.004 = 0.4%).
        intermediary_fee_usd: Intermediary bank charge, in USD
            (``intermediary_charge_usd`` in the file).
    """

    provider_id: str
    provider_name: str
    fx_markup: Decimal
    fixed_fee_usd: Decimal
    percentage_fee: Decimal
    intermediary_fee_usd: Decimal


@dataclass(frozen=True)
class CanonicalPricing:
    """The validated contents of providers.json.

    Attributes:
        providers: Providers in file order.
        tax_rate: ``gst_rate_on_fees`` from the file (0.18 = 18%), the tax
            rate to pass to ``compare_routes``.
        source: Path of the file that was read.
    """

    providers: tuple[CanonicalProvider, ...]
    tax_rate: Decimal
    source: Path


# ---------------------------------------------------------------------------
# Loading providers.json
# ---------------------------------------------------------------------------


def _reject_constant(name: str) -> Decimal:
    raise ValueError(f"must not contain {name}; use a finite number")


def _no_duplicate_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate key {key!r}")
        result[key] = value
    return result


def _number(record: dict[str, object], key: str, where: str) -> Decimal:
    """Return a finite, non-negative JSON number as an exact Decimal."""
    if key not in record:
        raise ValueError(f"{where}: missing required field {key!r}.")
    value = record[key]
    # JSON numbers are parsed straight to Decimal (never via float);
    # true/false, text and null are rejected.
    if not isinstance(value, Decimal):
        raise ValueError(
            f"{where}: {key} must be a number, got {type(value).__name__} {value!r}."
        )
    if value < 0:
        raise ValueError(f"{where}: {key} cannot be negative, got {value}.")
    return value


def _rate_below_one(record: dict[str, object], key: str, where: str) -> Decimal:
    value = _number(record, key, where)
    if value >= _ONE:
        raise ValueError(
            f"{where}: {key} must be a decimal below 1 (0.01 = 1%), got {value}."
        )
    return value


def _text(record: dict[str, object], key: str, where: str) -> str:
    """Return identity text exactly as written; never trimmed or altered."""
    if key not in record:
        raise ValueError(f"{where}: missing required field {key!r}.")
    value = record[key]
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{where}: {key} must be non-empty text, got {value!r}.")
    if value != value.strip():
        raise ValueError(
            f"{where}: {key} has leading or trailing spaces: {value!r}. "
            "Provider identity is used exactly as written, so fix it in the file."
        )
    return value


def load_canonical_pricing(
    path: Optional[Union[str, Path]] = None,
) -> CanonicalPricing:
    """Read and validate the canonical provider pricing file.

    Required fields: top-level ``gst_rate_on_fees`` and ``providers``; per
    provider ``provider_id``, ``name``, ``fx_markup``, ``fixed_fee_usd``,
    ``percentage_fee`` and ``intermediary_charge_usd``. Other fields (such
    as ``note`` or the settlement fields ``settle_min_days``,
    ``settle_max_days`` and ``cutoff_ist``) are allowed and ignored here.
    Numbers are read as exact ``Decimal`` values; ids and names are kept
    exactly as written.

    Args:
        path: File to read. Defaults to ``DEFAULT_PROVIDERS_PATH``.

    Raises:
        ValueError: If the file is missing or unreadable, is not valid JSON,
            or breaks a rule: a missing field, a value that is not a
            non-negative number, a rate of 1 (100%) or more, no providers,
            a provider id with spaces or other characters outside letters,
            digits, "_", "-" and ".", text with leading or trailing spaces,
            or a repeated provider id or name (ignoring case).
    """
    source = Path(path) if path is not None else DEFAULT_PROVIDERS_PATH
    try:
        text = source.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise ValueError(f"Provider pricing file not found: {source}") from None
    except OSError as error:
        raise ValueError(f"Cannot read provider pricing file {source}: {error}") from None
    try:
        data = json.loads(
            text,
            parse_float=Decimal,
            parse_int=Decimal,
            parse_constant=_reject_constant,
            object_pairs_hook=_no_duplicate_keys,
        )
    except ValueError as error:  # includes json.JSONDecodeError
        raise ValueError(f"Provider pricing file {source} is not valid JSON: {error}") from None

    if not isinstance(data, dict):
        raise ValueError(f"{source}: the top level must be a JSON object.")
    where = source.name
    tax_rate = _number(data, "gst_rate_on_fees", where)
    if tax_rate > _ONE:
        raise ValueError(f"{where}: gst_rate_on_fees must be from 0 to 1, got {tax_rate}.")
    rows = data.get("providers")
    if not isinstance(rows, list) or not rows:
        raise ValueError(f"{where}: 'providers' must be a non-empty list.")

    providers: list[CanonicalProvider] = []
    seen_ids: set[str] = set()
    seen_names: set[str] = set()
    for index, row in enumerate(rows):
        label = f"{where}: providers[{index}]"
        if not isinstance(row, dict):
            raise ValueError(f"{label} must be an object.")
        provider_id = _text(row, "provider_id", label)
        if not _PROVIDER_ID.fullmatch(provider_id):
            raise ValueError(
                f"{label}: provider_id must use only letters, digits, '_', '-' "
                f"or '.', with no spaces, got {provider_id!r}."
            )
        name = _text(row, "name", label)
        label = f"{where}: provider {name!r}"
        if provider_id.casefold() in seen_ids:
            raise ValueError(f"{where}: duplicate provider_id {provider_id!r}.")
        if name.casefold() in seen_names:
            raise ValueError(f"{where}: duplicate provider name {name!r}.")
        seen_ids.add(provider_id.casefold())
        seen_names.add(name.casefold())
        providers.append(
            CanonicalProvider(
                provider_id=provider_id,
                provider_name=name,
                fx_markup=_rate_below_one(row, "fx_markup", label),
                fixed_fee_usd=_number(row, "fixed_fee_usd", label),
                percentage_fee=_rate_below_one(row, "percentage_fee", label),
                intermediary_fee_usd=_number(row, "intermediary_charge_usd", label),
            )
        )
    return CanonicalPricing(tuple(providers), tax_rate, source)


# ---------------------------------------------------------------------------
# Currency conversion
# ---------------------------------------------------------------------------


def get_canonical_provider(
    provider_id: str, pricing: Optional[CanonicalPricing] = None
) -> CanonicalProvider:
    """Return the canonical provider whose ``provider_id`` is exactly ``provider_id``.

    The match is exact and case-sensitive (``"BANK"``, not ``"bank"``);
    nothing is trimmed or normalised.

    Args:
        provider_id: For example ``"PROV_A"``.
        pricing: Canonical pricing to search. Defaults to
            ``load_canonical_pricing()``.

    Raises:
        ValueError: If no provider has that id, ``provider_id`` is not
            text, ``pricing`` is not a ``CanonicalPricing``, or the pricing
            file is invalid.
    """
    if not isinstance(provider_id, str):
        raise ValueError(f"provider_id must be text (str), got {type(provider_id).__name__}.")
    if pricing is None:
        pricing = load_canonical_pricing()
    elif not isinstance(pricing, CanonicalPricing):
        raise ValueError("pricing must be a CanonicalPricing from load_canonical_pricing().")
    for provider in pricing.providers:
        if provider.provider_id == provider_id:
            return provider
    known = ", ".join(provider.provider_id for provider in pricing.providers)
    raise ValueError(f"Unknown provider_id {provider_id!r}. Known provider ids: {known}.")


def pricing_not_approved_message(currency: str) -> str:
    """The explanation given when ``currency`` has no approved provider pricing."""
    return (
        f"{currency} provider pricing is not approved: converting the USD fixed and "
        f"intermediary fees into {currency} awaits written Data-team approval. "
        "No fees or quotes are produced."
    )


def _check_rate(value: object, name: str) -> Decimal:
    """Return a finite Decimal rate above zero, or raise a clear ValueError."""
    if value is None:
        raise ValueError(f"{name} is missing (INR per 1 unit, as a Decimal).")
    if not isinstance(value, Decimal):
        raise ValueError(
            f"{name} must be a Decimal such as Decimal('83'), got {type(value).__name__}."
        )
    if not value.is_finite():
        raise ValueError(f"{name} must be a finite number, got {value}.")
    if value <= 0:
        raise ValueError(f"{name} must be greater than zero, got {value}.")
    return value


def convert_usd_fee(
    fee_usd: Decimal, usd_inr_rate: Decimal, invoice_inr_rate: Decimal
) -> Decimal:
    """Convert a USD fee into the invoice currency, unrounded.

    ``fee_usd × (usd_inr_rate / invoice_inr_rate)``, at 50 significant
    digits. Both rates are INR per one unit of their currency. Example:
    USD 15 with ₹83 per USD and ₹90 per EUR is EUR 13.8333…

    Raises:
        ValueError: If a rate is missing, not a Decimal, not finite or not
            above zero, or the fee is not a finite non-negative Decimal.
    """
    usd_rate = _check_rate(usd_inr_rate, "USD/INR rate")
    invoice_rate = _check_rate(invoice_inr_rate, "Invoice currency/INR rate")
    if not isinstance(fee_usd, Decimal) or not fee_usd.is_finite() or fee_usd < 0:
        raise ValueError(f"fee_usd must be a finite Decimal of at least 0, got {fee_usd!r}.")
    if fee_usd == 0:
        return fee_usd  # nothing to convert; keeps a plain 0 rather than 0E-50
    try:
        with localcontext(_CONTEXT):
            return fee_usd * (usd_rate / invoice_rate)
    except (InvalidOperation, Overflow) as error:
        raise ValueError(f"Cannot convert fee: numbers too large ({type(error).__name__}).") from None


def get_provider_configs(
    currency: str,
    *,
    usd_inr_rate: Decimal,
    invoice_inr_rate: Optional[Decimal] = None,
    pricing: Optional[CanonicalPricing] = None,
) -> list[ProviderConfig]:
    """Return cost-engine ProviderConfigs for an invoice in ``currency``.

    Fixed and intermediary fees are converted from USD into ``currency``;
    ``fx_markup`` and ``percentage_fee`` are copied unchanged. Every result
    has ``fee_currency == currency``, so it is accepted by ``compare_routes``
    for an invoice in that currency, and carries the canonical
    ``provider_id``, which ``compare_routes`` copies into each ``CostQuote``.

    Args:
        currency: one of ``PRICING_ENABLED_CURRENCIES``: USD, EUR or JPY.
            GBP, SGD, AED, AUD and CAD are supported by the conversion but
            disabled pending explicit Data-team confirmation, so they are
            refused.
        usd_inr_rate: INR per 1 USD. Always required.
        invoice_inr_rate: INR per 1 unit of ``currency``. Required for
            every currency except USD (for JPY: INR per 1 yen, such as
            ``Decimal("0.5736")``, not per 100 yen). For USD it may be left
            out; if given it must equal ``usd_inr_rate``. This is also the
            ``mid_market_rate`` to pass to ``compare_routes``.
        pricing: Canonical pricing to use. Defaults to
            ``load_canonical_pricing()`` (the canonical file).

    Returns:
        One ProviderConfig per canonical provider, in file order.

    Raises:
        ValueError: For a malformed or unsupported currency code, a currency
            whose pricing is not enabled (checked before any rate), a
            missing, zero, negative, non-finite or non-Decimal rate, or an
            invalid pricing file.
    """
    if not isinstance(currency, str) or not _CURRENCY_CODE.fullmatch(currency):
        raise ValueError(
            "currency must be a three-letter uppercase currency code such as "
            f"'EUR', got {currency!r}."
        )
    if currency not in SUPPORTED_CURRENCIES:
        raise ValueError(
            f"Unsupported currency {currency!r}. Supported currencies: "
            f"{', '.join(SUPPORTED_CURRENCIES)}."
        )
    if currency not in PRICING_ENABLED_CURRENCIES:
        raise ValueError(pricing_not_approved_message(currency))
    usd_rate = _check_rate(usd_inr_rate, "USD/INR rate")
    # The rate to convert into, or None for USD invoices (no conversion).
    convert_to_rate: Optional[Decimal] = None
    if currency == CANONICAL_FEE_CURRENCY:
        if invoice_inr_rate is not None and _check_rate(
            invoice_inr_rate, "USD/INR rate"
        ) != usd_rate:
            raise ValueError(
                "For a USD invoice, invoice_inr_rate is the USD/INR rate; "
                f"got two different values ({invoice_inr_rate} and {usd_rate})."
            )
    else:
        convert_to_rate = _check_rate(invoice_inr_rate, f"{currency}/INR rate")
    if pricing is None:
        pricing = load_canonical_pricing()
    elif not isinstance(pricing, CanonicalPricing):
        raise ValueError("pricing must be a CanonicalPricing from load_canonical_pricing().")

    def in_invoice_currency(fee_usd: Decimal) -> Decimal:
        if convert_to_rate is None:
            return fee_usd  # USD invoice: already in USD, no conversion
        return convert_usd_fee(fee_usd, usd_rate, convert_to_rate)

    return [
        ProviderConfig(
            provider_name=provider.provider_name,
            fx_markup=provider.fx_markup,
            fixed_fee=in_invoice_currency(provider.fixed_fee_usd),
            percentage_fee=provider.percentage_fee,
            intermediary_fee=in_invoice_currency(provider.intermediary_fee_usd),
            fee_currency=currency,
            provider_id=provider.provider_id,
        )
        for provider in pricing.providers
    ]
