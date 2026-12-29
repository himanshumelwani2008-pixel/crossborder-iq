"""Pydantic schemas for the Backend A Cost Engine.

These models describe:

* ``ProviderConfig``         - one payment provider's fee settings (input).
* ``CostCalculationInput``   - the invoice being paid (input).
* ``ProviderCostBreakdown``  - the estimated cost for one provider (output).
* ``ProviderComparison``     - all providers ranked, plus the cheapest (output).

Money handling rules
--------------------
* Every amount and rate is a ``decimal.Decimal``, never a ``float``.
* If a caller passes a float (for example from a parsed JSON request body),
  Pydantic converts it using its text form, so ``83.12`` becomes
  ``Decimal("83.12")`` rather than ``83.1200000000000045...``.
* When an output model is serialised to JSON (``model_dump_json()`` or
  ``model_dump(mode="json")``, which FastAPI uses), Decimal values are written
  as JSON **strings**, for example ``"total_inr_outlay": "839250.00"``.
  This is deliberate: it keeps the exact value instead of turning it into an
  imprecise JSON floating-point number. Frontends should treat these fields
  as decimal strings.

All rates are decimals, not percentages: ``0.015`` means 1.5 %.
"""

from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, field_validator

# Upper bound for every rate. 1 means 100 %. A value such as 1.5 is almost
# always someone typing "1.5 %" instead of 0.015, so it is rejected.
MAX_RATE = Decimal("1")


class ProviderConfig(BaseModel):
    """Fee settings for one payment provider.

    ``fixed_fee`` and ``intermediary_charge`` are in the *invoice currency*
    (for a USD invoice, ``25`` means USD 25).
    """

    # extra="forbid" turns a typo such as "fixed_fees" into a clear error
    # instead of silently ignoring it. frozen=True stops accidental edits.
    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str = Field(min_length=1, description="Provider display name, must be unique.")
    fixed_fee: Decimal = Field(
        ge=0, description="F: flat fee per payment, in the invoice currency."
    )
    percentage_fee: Decimal = Field(
        ge=0, le=MAX_RATE,
        description="p: fee as a decimal fraction of the invoice amount (0.005 = 0.5 %).",
    )
    fx_markup: Decimal = Field(
        ge=0, le=MAX_RATE,
        description="m: markup over the reference exchange rate, as a decimal (0.01 = 1 %).",
    )
    intermediary_charge: Decimal = Field(
        ge=0,
        description="I: expected correspondent/intermediary bank charge, in the invoice currency.",
    )
    tax_rate: Decimal = Field(
        ge=0, le=MAX_RATE,
        description="t: tax rate applied to F, I and the percentage fee, as a decimal (0.18 = 18 %).",
    )

    @field_validator("name")
    @classmethod
    def _strip_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("provider name must not be blank")
        return value


class CostCalculationInput(BaseModel):
    """The invoice to estimate costs for."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    invoice_amount: Decimal = Field(
        gt=0, description="A: invoice amount in the foreign (invoice) currency."
    )
    currency: str = Field(
        pattern=r"^[A-Z]{3}$",
        description="ISO 4217 code of the invoice currency, e.g. USD, EUR, GBP.",
    )
    exchange_rate: Decimal = Field(
        gt=0, description="r: INR per one unit of the invoice currency (reference rate)."
    )

    @field_validator("currency", mode="before")
    @classmethod
    def _normalise_currency(cls, value: object) -> object:
        # Accept " usd " and turn it into "USD" before the pattern check.
        if isinstance(value, str):
            return value.strip().upper()
        return value


class ProviderCostBreakdown(BaseModel):
    """Estimated cost of paying the invoice through one provider.

    All ``*_inr`` fields and ``total_inr_outlay`` are rounded to 2 decimal
    places (paise) with ROUND_HALF_UP. ``true_cost_percentage`` is rounded to
    4 decimal places. Each field is rounded independently from the unrounded
    calculation, so the rounded parts may differ from the rounded total by
    a paisa or so.

    This is a model-based ESTIMATE, not the final amount a bank will debit.
    """

    model_config = ConfigDict(frozen=True)

    provider_name: str = Field(description="Name of the provider this estimate is for.")
    invoice_amount: Decimal = Field(description="A: invoice amount in the invoice currency (as given).")
    currency: str = Field(description="Invoice currency code.")
    exchange_rate: Decimal = Field(description="r: INR per unit of invoice currency (as given).")
    principal_inr: Decimal = Field(description="A*r: invoice converted to INR at the reference rate.")
    fx_markup_cost_inr: Decimal = Field(description="A*r*m: cost of the provider's FX markup (not taxed).")
    fixed_fee_inr: Decimal = Field(description="r*F: fixed fee in INR, before tax.")
    percentage_fee_inr: Decimal = Field(description="r*p*A: percentage fee in INR, before tax.")
    intermediary_charge_inr: Decimal = Field(description="r*I: intermediary charge in INR, before tax.")
    tax_amount_inr: Decimal = Field(description="t*r*(F+I+p*A): tax on the provider fees.")
    additional_cost_inr: Decimal = Field(
        description="Cost = A*r*m + (1+t)*r*(F+I+p*A): everything paid on top of the principal."
    )
    total_inr_outlay: Decimal = Field(
        description="A*r + Cost: estimated total INR outlay. An estimate, not a guaranteed bank debit."
    )
    true_cost_percentage: Decimal = Field(
        description="(Cost / (A*r)) * 100: additional cost as a percentage of the principal."
    )


class ProviderComparison(BaseModel):
    """Every provider's estimate, ranked cheapest first."""

    model_config = ConfigDict(frozen=True)

    invoice_amount: Decimal = Field(description="A: invoice amount in the invoice currency.")
    currency: str = Field(description="Invoice currency code.")
    exchange_rate: Decimal = Field(description="r: INR per unit of invoice currency.")
    results: list[ProviderCostBreakdown] = Field(
        description="One estimate per provider, sorted by total_inr_outlay, lowest first."
    )
    cheapest_provider: str = Field(description="Name of the provider with the lowest estimated cost.")
