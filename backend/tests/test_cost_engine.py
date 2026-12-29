"""Tests for the Backend A Cost Engine.

Expected numbers were worked out by hand from the project formula,
    Cost = A*r*m + (1+t)*r*(F+I+p*A)
not by calling the code. Shared example: USD 10,000 at 83.25 INR/USD,
so the principal A*r = 832,500.00 INR.

Run from the repository root with:  python -m pytest backend/tests
"""

import json
from decimal import Decimal

import pytest
from pydantic import ValidationError

from backend.schemas.cost import CostCalculationInput, ProviderConfig
from backend.services.cost_engine import (
    DEFAULT_PROVIDERS_PATH,
    CostEngineError,
    EmptyProviderListError,
    ProviderConfigError,
    calculate_provider_cost,
    compare_providers,
    find_cheapest_provider,
    load_providers,
    parse_providers,
)

D = Decimal

ALPHA = {"name": "Alpha", "fixed_fee": "25", "percentage_fee": "0", "fx_markup": "0.01",
         "intermediary_charge": "20", "tax_rate": "0.18"}
BETA = {"name": "Beta", "fixed_fee": "5", "percentage_fee": "0.005", "fx_markup": "0.004",
        "intermediary_charge": "0", "tax_rate": "0.18"}
GAMMA = {"name": "Gamma", "fixed_fee": "0", "percentage_fee": "0.0035", "fx_markup": "0.0075",
         "intermediary_charge": "10", "tax_rate": "0.18"}


@pytest.fixture
def invoice() -> CostCalculationInput:
    return CostCalculationInput(invoice_amount="10000", currency="USD", exchange_rate="83.25")


# ---------------------------------------------------------------- normal case
def test_single_provider_breakdown(invoice):
    # Alpha by hand:
    #   fx markup   = 832500 * 0.01        = 8325
    #   fixed fee   = 83.25 * 25           = 2081.25
    #   pct fee     = 83.25 * 0 * 10000    = 0
    #   intermediary= 83.25 * 20           = 1665
    #   tax         = 0.18 * 3746.25       = 674.325   -> 674.33
    #   cost        = 8325 + 3746.25 + 674.325 = 12745.575 -> 12745.58
    result = calculate_provider_cost(invoice, ALPHA)

    assert result.provider_name == "Alpha"
    assert result.invoice_amount == D("10000")
    assert result.currency == "USD"
    assert result.exchange_rate == D("83.25")
    assert result.principal_inr == D("832500.00")
    assert result.fx_markup_cost_inr == D("8325.00")
    assert result.fixed_fee_inr == D("2081.25")
    assert result.percentage_fee_inr == D("0.00")
    assert result.intermediary_charge_inr == D("1665.00")
    assert result.tax_amount_inr == D("674.33")
    assert result.additional_cost_inr == D("12745.58")


def test_total_inr_outlay(invoice):
    # 832500 + 12745.575 = 845245.575 -> 845245.58
    assert calculate_provider_cost(invoice, ALPHA).total_inr_outlay == D("845245.58")


def test_true_cost_percentage(invoice):
    # 12745.575 / 832500 * 100 = 1.531 exactly
    assert calculate_provider_cost(invoice, ALPHA).true_cost_percentage == D("1.5310")


def test_percentage_fee_is_based_on_invoice_amount(invoice):
    # Beta: pct fee = 83.25 * 0.005 * 10000 = 4162.50
    result = calculate_provider_cost(invoice, BETA)
    assert result.percentage_fee_inr == D("4162.50")
    # tax = 0.18 * (416.25 + 0 + 4162.5) = 824.175 -> 824.18
    assert result.tax_amount_inr == D("824.18")


def test_provider_config_object_accepted(invoice):
    provider = ProviderConfig(**ALPHA)
    assert calculate_provider_cost(invoice, provider).total_inr_outlay == D("845245.58")


# ---------------------------------------------------------------- comparison
def test_compare_three_providers(invoice):
    comparison = compare_providers(invoice, [ALPHA, BETA, GAMMA])

    # Ranked by cost: Beta 8732.925 < Gamma 10664.325 < Alpha 12745.575
    assert [r.provider_name for r in comparison.results] == ["Beta", "Gamma", "Alpha"]
    totals = {r.provider_name: r.total_inr_outlay for r in comparison.results}
    assert totals == {
        "Beta": D("841232.93"),   # 832500 + 8732.925
        "Gamma": D("843164.33"),  # 832500 + 10664.325
        "Alpha": D("845245.58"),  # 832500 + 12745.575
    }
    pcts = {r.provider_name: r.true_cost_percentage for r in comparison.results}
    assert pcts == {"Beta": D("1.0490"), "Gamma": D("1.2810"), "Alpha": D("1.5310")}
    assert comparison.currency == "USD"
    assert comparison.invoice_amount == D("10000")


def test_cheapest_provider(invoice):
    assert compare_providers(invoice, [ALPHA, BETA, GAMMA]).cheapest_provider == "Beta"
    cheapest = find_cheapest_provider(invoice, [ALPHA, GAMMA, BETA])
    assert cheapest.provider_name == "Beta"
    assert cheapest.additional_cost_inr == D("8732.93")


def test_tie_keeps_configuration_order(invoice):
    twin = {**ALPHA, "name": "Alpha Twin"}
    assert find_cheapest_provider(invoice, [twin, ALPHA]).provider_name == "Alpha Twin"
    assert find_cheapest_provider(invoice, [ALPHA, twin]).provider_name == "Alpha"


def test_empty_provider_list(invoice):
    with pytest.raises(EmptyProviderListError):
        compare_providers(invoice, [])
    with pytest.raises(EmptyProviderListError):
        find_cheapest_provider(invoice, [])


# ---------------------------------------------------------------- invoice validation
@pytest.mark.parametrize("amount", ["0", "-100", "NaN", "Infinity", "abc", None])
def test_invalid_invoice_amount(amount):
    with pytest.raises(ValidationError):
        CostCalculationInput(invoice_amount=amount, currency="USD", exchange_rate="83")


@pytest.mark.parametrize("rate", ["0", "-83.25", "NaN", "", None])
def test_invalid_exchange_rate(rate):
    with pytest.raises(ValidationError):
        CostCalculationInput(invoice_amount="100", currency="USD", exchange_rate=rate)


@pytest.mark.parametrize("currency", ["US", "USDT", "12$", ""])
def test_invalid_currency(currency):
    with pytest.raises(ValidationError):
        CostCalculationInput(invoice_amount="100", currency=currency, exchange_rate="83")


def test_currency_is_normalised():
    assert CostCalculationInput(invoice_amount="1", currency=" eur ", exchange_rate="90").currency == "EUR"


def test_invoice_must_be_model():
    with pytest.raises(CostEngineError):
        calculate_provider_cost({"invoice_amount": "1"}, ALPHA)


# ---------------------------------------------------------------- provider validation
@pytest.mark.parametrize("field", ["fixed_fee", "percentage_fee", "fx_markup",
                                   "intermediary_charge", "tax_rate"])
def test_negative_fees_rejected(invoice, field):
    bad = {**ALPHA, field: "-0.01"}
    with pytest.raises(ProviderConfigError, match=field):
        calculate_provider_cost(invoice, bad)


@pytest.mark.parametrize("field", ["percentage_fee", "fx_markup", "tax_rate"])
def test_rates_above_100_percent_rejected(invoice, field):
    # 1.5 almost certainly means "1.5 %" typed wrongly; must be 0.015
    with pytest.raises(ProviderConfigError, match=field):
        calculate_provider_cost(invoice, {**ALPHA, field: "1.5"})


@pytest.mark.parametrize("field", ["name", "fixed_fee", "percentage_fee", "fx_markup",
                                   "intermediary_charge", "tax_rate"])
def test_missing_provider_field(invoice, field):
    incomplete = {k: v for k, v in ALPHA.items() if k != field}
    with pytest.raises(ProviderConfigError, match=field):
        compare_providers(invoice, [BETA, incomplete])


def test_unknown_provider_field_rejected(invoice):
    with pytest.raises(ProviderConfigError, match="fixed_fees"):
        calculate_provider_cost(invoice, {**ALPHA, "fixed_fees": "1"})


def test_blank_and_duplicate_names_rejected(invoice):
    with pytest.raises(ProviderConfigError):
        calculate_provider_cost(invoice, {**ALPHA, "name": "   "})
    with pytest.raises(ProviderConfigError, match="duplicate"):
        compare_providers(invoice, [ALPHA, {**BETA, "name": "alpha"}])


def test_providers_must_be_a_list(invoice):
    with pytest.raises(ProviderConfigError):
        compare_providers(invoice, ALPHA)


# ---------------------------------------------------------------- precision and rounding
def test_outputs_are_decimal_with_expected_places(invoice):
    result = calculate_provider_cost(invoice, GAMMA)
    money_fields = ["principal_inr", "fx_markup_cost_inr", "fixed_fee_inr", "percentage_fee_inr",
                    "intermediary_charge_inr", "tax_amount_inr", "additional_cost_inr",
                    "total_inr_outlay"]
    for name in money_fields:
        value = getattr(result, name)
        assert isinstance(value, Decimal), name
        assert value.as_tuple().exponent == -2, name
    assert result.true_cost_percentage.as_tuple().exponent == -4


def test_round_half_up(invoice):
    # Gamma tax = 0.18 * 3746.25 = 674.325 exactly. ROUND_HALF_UP gives 674.33
    # (banker's rounding would give 674.32).
    assert calculate_provider_cost(invoice, GAMMA).tax_amount_inr == D("674.33")


def test_no_rounding_before_the_final_step():
    # Each fee is 0.004 INR, which on its own rounds to 0.00, but the cost is
    # 0.008 INR, which rounds to 0.01. Rounding early would wrongly give 0.00.
    invoice = CostCalculationInput(invoice_amount="1", currency="USD", exchange_rate="1")
    provider = {"name": "Tiny", "fixed_fee": "0.004", "percentage_fee": "0", "fx_markup": "0",
                "intermediary_charge": "0.004", "tax_rate": "0"}
    result = calculate_provider_cost(invoice, provider)
    assert result.fixed_fee_inr == D("0.00")
    assert result.intermediary_charge_inr == D("0.00")
    assert result.additional_cost_inr == D("0.01")
    assert result.total_inr_outlay == D("1.01")


def test_float_inputs_do_not_leak_binary_error():
    # 0.1 and 0.2 as floats are inexact; they must be converted by text value.
    invoice = CostCalculationInput(invoice_amount=0.1, currency="USD", exchange_rate=0.2)
    assert invoice.invoice_amount == D("0.1")
    assert invoice.exchange_rate == D("0.2")
    provider = {"name": "P", "fixed_fee": 0, "percentage_fee": 0, "fx_markup": 0.5,
                "intermediary_charge": 0, "tax_rate": 0}
    result = calculate_provider_cost(invoice, provider)
    # A*r = 0.02, markup = 0.01 exactly, total = 0.03 exactly, pct = 50%
    assert result.fx_markup_cost_inr == D("0.01")
    assert result.total_inr_outlay == D("0.03")
    assert result.true_cost_percentage == D("50.0000")


def test_large_invoice_keeps_precision():
    invoice = CostCalculationInput(invoice_amount="123456789.12", currency="USD", exchange_rate="83.4567")
    result = calculate_provider_cost(invoice, BETA)
    # A*r = 123456789.12 * 83.4567 = 10303296212.551104 exactly
    #     (= 123456789.12*83 + 123456789.12*0.4567 = 10246913496.96 + 56382715.591104)
    # A float would only carry ~16 significant digits; Decimal keeps them all.
    assert result.principal_inr == D("10303296212.55")


def test_json_serialises_money_as_strings(invoice):
    comparison = compare_providers(invoice, [ALPHA, BETA, GAMMA])
    payload = json.loads(comparison.model_dump_json())
    first = payload["results"][0]
    assert first["total_inr_outlay"] == "841232.93"
    assert first["true_cost_percentage"] == "1.0490"
    assert payload["cheapest_provider"] == "Beta"


# ---------------------------------------------------------------- provider file
def test_bundled_providers_file_loads(invoice):
    providers = load_providers()
    assert len(providers) >= 3
    assert all("fictional" in p.name.lower() for p in providers)
    assert compare_providers(invoice, providers).cheapest_provider == "Beta Remit (fictional)"
    assert DEFAULT_PROVIDERS_PATH.name == "providers.json"


def test_load_providers_reads_decimals_exactly(tmp_path):
    path = tmp_path / "p.json"
    # The file holds the JSON number 0.1 (not a string); it must load as exactly 0.1.
    path.write_text('{"providers": [{"name": "X", "fixed_fee": 0, "percentage_fee": 0.1, '
                    '"fx_markup": 0, "intermediary_charge": 0, "tax_rate": 0}]}')
    assert load_providers(path)[0].percentage_fee == D("0.1")


def test_load_providers_errors(tmp_path):
    with pytest.raises(ProviderConfigError, match="not found"):
        load_providers(tmp_path / "missing.json")

    broken = tmp_path / "broken.json"
    broken.write_text("{not json")
    with pytest.raises(ProviderConfigError, match="not valid JSON"):
        load_providers(broken)

    no_key = tmp_path / "nokey.json"
    no_key.write_text("[]")
    with pytest.raises(ProviderConfigError, match="providers"):
        load_providers(no_key)

    empty = tmp_path / "empty.json"
    empty.write_text('{"providers": []}')
    with pytest.raises(EmptyProviderListError):
        load_providers(empty)


def test_parse_providers_returns_models():
    providers = parse_providers([ALPHA, BETA])
    assert all(isinstance(p, ProviderConfig) for p in providers)
    assert providers[1].percentage_fee == D("0.005")
