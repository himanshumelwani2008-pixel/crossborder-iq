"""Route quotes for one invoice, with provider ids, for Backend C (Backend A).

This is the integration layer between Backend A and the API::

    providers.json -> get_provider_configs() -> compare_routes() -> quote_invoice_routes()
                      (fees in invoice currency)  (unchanged engine)  (adds provider_id, status)

``quote_invoice_routes`` prices one invoice with every canonical provider
and returns a ``RouteQuotes``:

* ``status == "available"``: one ``ProviderQuote`` per provider, ranked
  cheapest first, each with ``provider_id`` (from the canonical file) and
  ``provider_name`` (display name, such as ``"Bank wire"``). The wrapped
  ``CostQuote`` carries the same ``provider_id`` and ``provider_name``.
* ``status == "unavailable"``: no quotes and no ranking, and ``unavailable_reason`` says
  why: ``"unsupported_currency"``, ``"pricing_not_approved"``,
  ``"missing_rate"`` or ``"invalid_rate"`` (checked in that order), with a
  plain ``message``. No rate or price is ever substituted.

Availability is decided per invoice: every provider is priced from the
same validated file and the same two rates, so either all providers are
quoted or none is. ``available_currencies(inr_rates)`` says in advance
which supported currencies can be quoted with a given set of rates.

An invoice that is itself invalid (empty id, amount not above zero,
malformed currency code) is a bad request, not an unavailable quote:
``ValueError`` is raised, as in the cost engine. So is an invalid pricing
file.

Rates are passed in by the caller (the Data/integration layer) as INR per 1
unit of each currency; nothing here fetches rates or calls any service, and
nothing here sees rate dates: using one approved snapshot per comparison is
the caller's rule. The cost formula is unchanged.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import asdict, dataclass
from decimal import Decimal
from typing import Optional

from backend.cost_engine import compare_routes, validate_invoice
from backend.cost_models import CostQuote, Invoice
from backend.provider_configs import (
    CANONICAL_FEE_CURRENCY,
    PRICING_ENABLED_CURRENCIES,
    SUPPORTED_CURRENCIES,
    CanonicalPricing,
    get_provider_configs,
    load_canonical_pricing,
    pricing_approval,
    pricing_not_approved_message,
)

__all__ = [
    "AVAILABLE",
    "UNAVAILABLE",
    "UNSUPPORTED_CURRENCY",
    "PRICING_NOT_APPROVED",
    "MISSING_RATE",
    "INVALID_RATE",
    "ProviderQuote",
    "RouteQuotes",
    "available_currencies",
    "quote_invoice_routes",
]

AVAILABLE = "available"
UNAVAILABLE = "unavailable"
#: Reasons a quote can be unavailable.
UNSUPPORTED_CURRENCY = "unsupported_currency"
PRICING_NOT_APPROVED = "pricing_not_approved"
MISSING_RATE = "missing_rate"
INVALID_RATE = "invalid_rate"


@dataclass(frozen=True)
class ProviderQuote:
    """One provider's quote with its canonical identity.

    Attributes:
        provider_id: Stable id from providers.json, such as ``"BANK"``.
        provider_name: Display name from providers.json, such as
            ``"Bank wire"``. Always equal to ``quote.provider_name``.
        quote: The cost engine's quote; ``quote.provider_id`` always equals
            ``provider_id``.
    """

    provider_id: str
    provider_name: str
    quote: CostQuote


@dataclass(frozen=True)
class RouteQuotes:
    """Every provider's quote for one invoice, or why there are none.

    Attributes:
        invoice_id: The invoice's id.
        invoice_currency: The invoice's currency code.
        status: ``"available"`` or ``"unavailable"``.
        quotes: Ranked cheapest first; empty when unavailable.
        cheapest_provider_id: Id of the first quote, or None.
        most_expensive_provider_id: Id of the last quote, or None.
        unavailable_reason: ``"unsupported_currency"``,
            ``"pricing_not_approved"``, ``"missing_rate"`` or
            ``"invalid_rate"`` when unavailable, otherwise None.
        message: Plain explanation when unavailable, otherwise None.
        pricing_approval: Backend A's ``pricing_approval(currency)`` status,
            set on every result. Never an approval: for an available result
            it is ``"project_supported_unconfirmed"``.
    """

    invoice_id: str
    invoice_currency: str
    status: str
    quotes: tuple[ProviderQuote, ...] = ()
    cheapest_provider_id: Optional[str] = None
    most_expensive_provider_id: Optional[str] = None
    unavailable_reason: Optional[str] = None
    message: Optional[str] = None
    pricing_approval: Optional[str] = None

    def to_dict(self) -> dict[str, object]:
        """Return a JSON-safe dict for an API response.

        Decimals become strings (``"1245.00"``) so no precision is lost.
        Each quote has ``provider_id`` and ``provider_name`` first, then the
        other ``CostQuote`` fields in their declared order (the key order is
        the same as before ``CostQuote.provider_id`` existed).
        """
        quotes: list[dict[str, object]] = []
        for item in self.quotes:
            row: dict[str, object] = {"provider_id": item.provider_id}
            row.update(
                {key: _json_value(value) for key, value in asdict(item.quote).items() if key != "provider_id"}
            )
            quotes.append(row)
        return {
            "invoice_id": self.invoice_id,
            "invoice_currency": self.invoice_currency,
            "status": self.status,
            "pricing_approval": self.pricing_approval,
            "unavailable_reason": self.unavailable_reason,
            "message": self.message,
            "cheapest_provider_id": self.cheapest_provider_id,
            "most_expensive_provider_id": self.most_expensive_provider_id,
            "quotes": quotes,
        }


def _canonical_id(quote: CostQuote) -> str:
    """The quote's provider_id; canonical configs always set it."""
    if quote.provider_id is None:  # pragma: no cover - get_provider_configs always sets it
        raise ValueError(f"Quote for {quote.provider_name!r} has no provider_id.")
    return quote.provider_id


def _json_value(value: object) -> object:
    return str(value) if isinstance(value, Decimal) else value


def _rate_problem(inr_rates: Mapping[str, object], code: str) -> Optional[tuple[str, str]]:
    """Return (reason, message) if the rate for ``code`` is unusable, else None."""
    if code not in inr_rates or inr_rates[code] is None:
        return MISSING_RATE, f"{code}/INR rate is missing (INR per 1 {code}); no rate is assumed."
    value = inr_rates[code]
    if not isinstance(value, Decimal):
        return INVALID_RATE, (
            f"{code}/INR rate must be a Decimal such as Decimal('83'), "
            f"got {type(value).__name__}."
        )
    if not value.is_finite() or value <= 0:
        return INVALID_RATE, f"{code}/INR rate must be a finite number above zero, got {value}."
    return None


def available_currencies(inr_rates: Mapping[str, Decimal]) -> tuple[str, ...]:
    """Supported currencies that can actually be quoted with these rates.

    ``SUPPORTED_CURRENCIES`` lists what the conversion logic handles. A
    currency can be quoted only if its provider pricing is enabled
    (``PRICING_ENABLED_CURRENCIES``) **and** ``inr_rates`` has a valid USD
    rate and a valid rate for that currency. This function only checks the
    rates it is given: choosing the source, its freshness and approving each
    rate belong to the integration layer, with the Data team, and nothing is
    filled in from elsewhere. With the current snapshot
    ``12_live_data/fx_latest.json`` the result is USD and JPY: EUR has no
    rate there, and GBP, SGD, AED, AUD and CAD have pricing disabled.
    Whether a supplied rate is approved, and from the right observation
    date, is not visible here: the caller must pass only such rates.

    Args:
        inr_rates: INR per 1 unit of each currency, as Decimals.

    Returns:
        The quotable currencies, in ``SUPPORTED_CURRENCIES`` order; empty if
        the USD rate is missing or invalid.

    Raises:
        ValueError: If ``inr_rates`` is not a mapping.
    """
    if not isinstance(inr_rates, Mapping):
        raise ValueError(
            "inr_rates must be a mapping of currency code to Decimal, "
            f"got {type(inr_rates).__name__}."
        )
    if _rate_problem(inr_rates, CANONICAL_FEE_CURRENCY) is not None:
        return ()
    return tuple(
        code
        for code in SUPPORTED_CURRENCIES
        if code in PRICING_ENABLED_CURRENCIES and _rate_problem(inr_rates, code) is None
    )


def quote_invoice_routes(
    invoice: Invoice,
    inr_rates: Mapping[str, Decimal],
    *,
    pricing: Optional[CanonicalPricing] = None,
) -> RouteQuotes:
    """Quote every canonical provider for ``invoice``.

    Args:
        invoice: The invoice to price (``Invoice`` from ``backend.cost_models``).
        inr_rates: INR per 1 unit of each currency, as Decimals, from the
            Data/integration layer, for example
            ``{"USD": Decimal("83"), "JPY": Decimal("0.55")}``. USD is always
            needed (the canonical fees are in USD); the invoice currency's
            rate is needed too and is used as the ``mid_market_rate``. JPY is
            per 1 yen, not per 100 yen. Other entries are ignored.
        pricing: Canonical pricing. Defaults to ``load_canonical_pricing()``.

    Returns:
        A ``RouteQuotes``: available with ranked quotes, or unavailable with a
        reason and message. Reasons are checked in this order:
        ``unsupported_currency``, ``pricing_not_approved`` (GBP, SGD, AED, AUD, CAD:
        whatever rates are given), ``missing_rate``, ``invalid_rate``.

    Raises:
        ValueError: If the invoice is invalid, ``inr_rates`` is not a mapping,
            ``pricing`` is not a ``CanonicalPricing``, or the pricing file is
            invalid.
    """
    validate_invoice(invoice)
    if not isinstance(inr_rates, Mapping):
        raise ValueError(
            "inr_rates must be a mapping of currency code to Decimal, "
            f"got {type(inr_rates).__name__}."
        )
    if pricing is None:
        pricing = load_canonical_pricing()
    elif not isinstance(pricing, CanonicalPricing):
        raise ValueError("pricing must be a CanonicalPricing from load_canonical_pricing().")

    currency = invoice.currency

    def unavailable(reason: str, message: str) -> RouteQuotes:
        return RouteQuotes(
            invoice_id=invoice.invoice_id,
            invoice_currency=currency,
            status=UNAVAILABLE,
            unavailable_reason=reason,
            message=message,
            pricing_approval=pricing_approval(currency),
        )

    if currency not in SUPPORTED_CURRENCIES:
        return unavailable(
            UNSUPPORTED_CURRENCY,
            f"Unsupported currency {currency!r}. Supported currencies: "
            f"{', '.join(SUPPORTED_CURRENCIES)}.",
        )
    if currency not in PRICING_ENABLED_CURRENCIES:
        return unavailable(PRICING_NOT_APPROVED, pricing_not_approved_message(currency))
    for code in dict.fromkeys((CANONICAL_FEE_CURRENCY, currency)):  # USD first, no repeats
        problem = _rate_problem(inr_rates, code)
        if problem is not None:
            return unavailable(*problem)

    usd_rate = inr_rates[CANONICAL_FEE_CURRENCY]
    invoice_rate = inr_rates[currency]
    configs = get_provider_configs(
        currency, usd_inr_rate=usd_rate, invoice_inr_rate=invoice_rate, pricing=pricing
    )
    comparison = compare_routes(invoice, configs, invoice_rate, pricing.tax_rate)

    quotes = tuple(
        ProviderQuote(_canonical_id(quote), quote.provider_name, quote) for quote in comparison.quotes
    )
    return RouteQuotes(
        invoice_id=invoice.invoice_id,
        invoice_currency=currency,
        status=AVAILABLE,
        quotes=quotes,
        cheapest_provider_id=quotes[0].provider_id,
        most_expensive_provider_id=quotes[-1].provider_id,
        pricing_approval=pricing_approval(currency),
    )
