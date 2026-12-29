"""Backend A - Cost Engine.

Estimates how much an Indian business pays, in INR, to settle a foreign
currency invoice through different payment providers, and finds the cheapest.

Formula (project specification)
-------------------------------
    Cost (INR)            = A*r*m + (1+t)*r*(F + I + p*A)
    Total INR Outlay      = A*r + Cost
    True Cost Percentage  = (Cost / (A*r)) * 100

    A = invoice amount (invoice currency)    r = INR per unit of invoice currency
    m = FX markup (decimal)                  F = fixed fee (invoice currency)
    I = intermediary charge (invoice cur.)   p = percentage fee (decimal, of A)
    t = tax rate on F, I and p*A (decimal; the FX markup is not taxed)

Rounding policy
---------------
* Every calculation uses ``decimal.Decimal`` and stays UNROUNDED internally.
* Only the final output values are rounded, using ROUND_HALF_UP:
    - INR money values  -> 2 decimal places (paise), e.g. 1234.565 -> 1234.57
    - true_cost_percentage -> 4 decimal places
* Provider ranking uses the unrounded cost, so rounding never changes which
  provider is cheapest. On an exact tie the provider listed first in the
  configuration wins.

Scope
-----
This module only estimates costs. It does NOT know the actual bank debit,
settlement amounts, arrival times or reconciliation status; those belong to
Backend C. The output is an estimate, not a guaranteed final debit.

Usage (from Backend C)
----------------------
    from backend.schemas.cost import CostCalculationInput
    from backend.services.cost_engine import compare_providers, load_providers

    providers = load_providers()
    invoice = CostCalculationInput(invoice_amount="10000", currency="USD",
                                   exchange_rate="83.25")
    comparison = compare_providers(invoice, providers)
"""

import json
from collections.abc import Mapping, Sequence
from decimal import ROUND_HALF_UP, Decimal, localcontext
from pathlib import Path

from pydantic import ValidationError

from backend.schemas.cost import (
    CostCalculationInput,
    ProviderComparison,
    ProviderConfig,
    ProviderCostBreakdown,
)

# Where the sample provider file lives. Pass another path to load_providers()
# to use different data without changing any code.
DEFAULT_PROVIDERS_PATH = Path(__file__).resolve().parent.parent / "data" / "providers.json"

INR_QUANTUM = Decimal("0.01")          # round INR to paise
PERCENTAGE_QUANTUM = Decimal("0.0001")  # round percentages to 4 places
ROUNDING = ROUND_HALF_UP

# Plenty of significant digits so intermediate results are never cut short.
# (Python's default is 28; large invoices times rates fit easily in 50.)
_CALCULATION_PRECISION = 50


# --------------------------------------------------------------------------
# Errors
# --------------------------------------------------------------------------
class CostEngineError(ValueError):
    """Base class for every error raised by the cost engine."""


class ProviderConfigError(CostEngineError):
    """A provider configuration is missing fields or has invalid values."""


class EmptyProviderListError(CostEngineError):
    """A comparison was requested with no providers configured."""


# --------------------------------------------------------------------------
# Provider loading and validation
# --------------------------------------------------------------------------
def parse_providers(raw_providers: Sequence[ProviderConfig | Mapping]) -> list[ProviderConfig]:
    """Validate a list of provider dicts (or ProviderConfig objects).

    Raises:
        EmptyProviderListError: if the list is empty.
        ProviderConfigError: if any provider is invalid or names are duplicated.
    """
    if isinstance(raw_providers, (str, bytes, Mapping)) or not isinstance(raw_providers, Sequence):
        raise ProviderConfigError("providers must be a list of provider objects")
    if len(raw_providers) == 0:
        raise EmptyProviderListError("no providers configured: at least one provider is required")

    providers: list[ProviderConfig] = []
    seen_names: set[str] = set()
    for index, raw in enumerate(raw_providers):
        if isinstance(raw, ProviderConfig):
            provider = raw
        elif isinstance(raw, Mapping):
            try:
                provider = ProviderConfig.model_validate(dict(raw))
            except ValidationError as exc:
                label = raw.get("name") or f"#{index}"
                raise ProviderConfigError(
                    f"invalid provider {label!r} (position {index}): {_describe(exc)}"
                ) from exc
        else:
            raise ProviderConfigError(
                f"provider at position {index} must be an object, got {type(raw).__name__}"
            )

        key = provider.name.casefold()
        if key in seen_names:
            raise ProviderConfigError(f"duplicate provider name: {provider.name!r}")
        seen_names.add(key)
        providers.append(provider)
    return providers


def load_providers(path: str | Path | None = None) -> list[ProviderConfig]:
    """Load and validate providers from a JSON file.

    The file must look like ``{"providers": [ {...}, {...} ]}``; other
    top-level keys (such as a disclaimer) are ignored. Numbers are read
    straight into Decimal, so ``0.015`` in the file is exactly 0.015.
    """
    file_path = Path(path) if path is not None else DEFAULT_PROVIDERS_PATH
    try:
        with file_path.open(encoding="utf-8") as handle:
            data = json.load(handle, parse_float=Decimal)
    except FileNotFoundError as exc:
        raise ProviderConfigError(f"provider file not found: {file_path}") from exc
    except json.JSONDecodeError as exc:
        raise ProviderConfigError(f"provider file is not valid JSON: {file_path}: {exc}") from exc

    if not isinstance(data, dict) or "providers" not in data:
        raise ProviderConfigError(f'provider file must contain a top-level "providers" list: {file_path}')
    return parse_providers(data["providers"])


# --------------------------------------------------------------------------
# Calculations
# --------------------------------------------------------------------------
def _round_inr(value: Decimal) -> Decimal:
    return value.quantize(INR_QUANTUM, rounding=ROUNDING)


def _round_percentage(value: Decimal) -> Decimal:
    return value.quantize(PERCENTAGE_QUANTUM, rounding=ROUNDING)


def _calculate(invoice: CostCalculationInput, provider: ProviderConfig) -> tuple[Decimal, ProviderCostBreakdown]:
    """Return (unrounded cost, rounded breakdown) for one provider."""
    A = invoice.invoice_amount
    r = invoice.exchange_rate
    m = provider.fx_markup
    F = provider.fixed_fee
    I = provider.intermediary_charge  # noqa: E741 - matches the formula letter
    p = provider.percentage_fee
    t = provider.tax_rate

    with localcontext() as ctx:
        ctx.prec = _CALCULATION_PRECISION

        principal = A * r                    # A*r
        fx_markup_cost = A * r * m           # A*r*m
        fixed_fee = r * F                    # r*F
        percentage_fee = r * p * A           # r*p*A
        intermediary = r * I                 # r*I
        taxable_fees = fixed_fee + intermediary + percentage_fee  # r*(F+I+p*A)
        tax = t * taxable_fees               # t*r*(F+I+p*A)

        cost = fx_markup_cost + taxable_fees + tax  # = A*r*m + (1+t)*r*(F+I+p*A)
        total_outlay = principal + cost
        true_cost_pct = cost / principal * 100      # principal > 0 is guaranteed by validation

    breakdown = ProviderCostBreakdown(
        provider_name=provider.name,
        invoice_amount=A,
        currency=invoice.currency,
        exchange_rate=r,
        principal_inr=_round_inr(principal),
        fx_markup_cost_inr=_round_inr(fx_markup_cost),
        fixed_fee_inr=_round_inr(fixed_fee),
        percentage_fee_inr=_round_inr(percentage_fee),
        intermediary_charge_inr=_round_inr(intermediary),
        tax_amount_inr=_round_inr(tax),
        additional_cost_inr=_round_inr(cost),
        total_inr_outlay=_round_inr(total_outlay),
        true_cost_percentage=_round_percentage(true_cost_pct),
    )
    return cost, breakdown


def _as_provider(provider: ProviderConfig | Mapping) -> ProviderConfig:
    return parse_providers([provider])[0]


def calculate_provider_cost(
    invoice: CostCalculationInput, provider: ProviderConfig | Mapping
) -> ProviderCostBreakdown:
    """Estimate the cost of paying ``invoice`` through one ``provider``.

    ``provider`` may be a ProviderConfig or a plain dict with the same fields;
    a dict is validated first and raises ProviderConfigError if invalid.
    """
    _require_invoice(invoice)
    _, breakdown = _calculate(invoice, _as_provider(provider))
    return breakdown


def compare_providers(
    invoice: CostCalculationInput, providers: Sequence[ProviderConfig | Mapping]
) -> ProviderComparison:
    """Estimate costs for every provider and rank them, cheapest first.

    Raises:
        EmptyProviderListError: if ``providers`` is empty.
        ProviderConfigError: if any provider is invalid.
    """
    _require_invoice(invoice)
    validated = parse_providers(providers)

    calculated = [_calculate(invoice, provider) for provider in validated]
    # sorted() is stable: on an exact tie the earlier provider stays first.
    calculated.sort(key=lambda item: item[0])
    results = [breakdown for _, breakdown in calculated]

    return ProviderComparison(
        invoice_amount=invoice.invoice_amount,
        currency=invoice.currency,
        exchange_rate=invoice.exchange_rate,
        results=results,
        cheapest_provider=results[0].provider_name,
    )


def find_cheapest_provider(
    invoice: CostCalculationInput, providers: Sequence[ProviderConfig | Mapping]
) -> ProviderCostBreakdown:
    """Return the breakdown of the lowest-cost provider."""
    return compare_providers(invoice, providers).results[0]


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------
def _require_invoice(invoice: object) -> None:
    if not isinstance(invoice, CostCalculationInput):
        raise CostEngineError(
            "invoice must be a CostCalculationInput; build one with "
            "CostCalculationInput(invoice_amount=..., currency=..., exchange_rate=...)"
        )


def _describe(exc: ValidationError) -> str:
    """Turn a Pydantic error into one readable line, e.g. 'fixed_fee: ...'."""
    parts = []
    for error in exc.errors():
        field = ".".join(str(loc) for loc in error["loc"]) or "provider"
        parts.append(f"{field}: {error['msg']}")
    return "; ".join(parts)
