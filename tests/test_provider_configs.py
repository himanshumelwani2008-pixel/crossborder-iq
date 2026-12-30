"""Tests for the multi-currency provider configurations (Backend A).

Run from the repository root:

    python -m pytest tests/test_provider_configs.py -v

All provider fees are synthetic prototype assumptions, and the exchange
rates below are illustrative test fixtures, not live rates.
"""

from __future__ import annotations

import ast
import inspect
from dataclasses import fields, replace
from decimal import ROUND_HALF_UP, Decimal

import pytest

from backend import provider_configs
from backend.cost_engine import calculate_payment_cost, compare_routes
from backend.cost_models import CostComparison, CostQuote, Invoice, ProviderConfig
from backend.provider_configs import SUPPORTED_CURRENCIES, get_provider_configs

CURRENCIES = ("USD", "EUR", "GBP", "SGD")
PROVIDER_NAMES = ("Bank Wire", "Provider A", "Provider B", "Provider C")
AMOUNT = Decimal("1000")
TAX = Decimal("0.18")
#: Illustrative mid-market rates (INR per unit). Test fixtures, not live rates.
RATES = {
    "USD": Decimal("83"),
    "EUR": Decimal("90"),
    "GBP": Decimal("105"),
    "SGD": Decimal("62"),
}

# The approved synthetic fee assumptions, written out independently of
# backend/provider_configs.py: (fx_markup, fixed_fee, percentage_fee,
# intermediary_fee).
APPROVED_FEES = {
    "Bank Wire": ("0.012", "15", "0.001", "25"),
    "Provider A": ("0.001", "2", "0.01", "0"),
    "Provider B": ("0.002", "70", "0.0005", "0"),
    "Provider C": ("0.006", "10", "0.003", "0"),
}

# Expected results for a 1,000-unit invoice at 18% tax, worked out by hand
# from the approved formula (not from engine code):
#   FX markup = A × r × m, fixed fee = F × r, percentage fee = p × A × r,
#   intermediary fee = I × r, tax = t × (fees), cost = A×r×m + (1+t)×r×(F+I+p×A),
#   outlay = A × r + cost, true cost % = cost / (A × r) × 100.
# Columns: fx markup, fixed fee, percentage fee, intermediary fee, tax,
#          total additional cost, total rupee outlay, true cost %.
EXPECTED = {
    "USD": {  # rate 83
        "Bank Wire": ("996.00", "1245.00", "83.00", "2075.00", "612.54", "5011.54", "88011.54", "6.0380"),
        "Provider A": ("83.00", "166.00", "830.00", "0.00", "179.28", "1258.28", "84258.28", "1.5160"),
        "Provider B": ("166.00", "5810.00", "41.50", "0.00", "1053.27", "7070.77", "90070.77", "8.5190"),
        "Provider C": ("498.00", "830.00", "249.00", "0.00", "194.22", "1771.22", "84771.22", "2.1340"),
    },
    "EUR": {  # rate 90
        "Bank Wire": ("1080.00", "1350.00", "90.00", "2250.00", "664.20", "5434.20", "95434.20", "6.0380"),
        "Provider A": ("90.00", "180.00", "900.00", "0.00", "194.40", "1364.40", "91364.40", "1.5160"),
        "Provider B": ("180.00", "6300.00", "45.00", "0.00", "1142.10", "7667.10", "97667.10", "8.5190"),
        "Provider C": ("540.00", "900.00", "270.00", "0.00", "210.60", "1920.60", "91920.60", "2.1340"),
    },
    "GBP": {  # rate 105
        "Bank Wire": ("1260.00", "1575.00", "105.00", "2625.00", "774.90", "6339.90", "111339.90", "6.0380"),
        "Provider A": ("105.00", "210.00", "1050.00", "0.00", "226.80", "1591.80", "106591.80", "1.5160"),
        "Provider B": ("210.00", "7350.00", "52.50", "0.00", "1332.45", "8944.95", "113944.95", "8.5190"),
        "Provider C": ("630.00", "1050.00", "315.00", "0.00", "245.70", "2240.70", "107240.70", "2.1340"),
    },
    "SGD": {  # rate 62
        "Bank Wire": ("744.00", "930.00", "62.00", "1550.00", "457.56", "3743.56", "65743.56", "6.0380"),
        "Provider A": ("62.00", "124.00", "620.00", "0.00", "133.92", "939.92", "62939.92", "1.5160"),
        "Provider B": ("124.00", "4340.00", "31.00", "0.00", "786.78", "5281.78", "67281.78", "8.5190"),
        "Provider C": ("372.00", "620.00", "186.00", "0.00", "145.08", "1323.08", "63323.08", "2.1340"),
    },
}
EXPECTED_FIELDS = (
    "fx_markup_cost_inr",
    "fixed_fee_inr",
    "percentage_fee_inr",
    "intermediary_fee_inr",
    "tax_amount_inr",
    "total_additional_cost_inr",
    "total_rupee_outlay",
    "true_cost_percentage",
)
INR_FIELDS = (
    "fx_markup_cost_inr",
    "fixed_fee_inr",
    "percentage_fee_inr",
    "intermediary_fee_inr",
    "tax_amount_inr",
    "total_fee_cost_inr",
    "total_additional_cost_inr",
    "total_rupee_outlay",
)


def invoice(currency: str, amount: Decimal = AMOUNT) -> Invoice:
    return Invoice(invoice_id=f"INV-{currency}", amount=amount, currency=currency)


def compare(currency: str) -> CostComparison:
    return compare_routes(
        invoice(currency), get_provider_configs(currency), RATES[currency], TAX
    )


def by_name(comparison: CostComparison) -> dict[str, CostQuote]:
    return {q.provider_name: q for q in comparison.quotes}


# ---------------------------------------------------------------------------
# The configurations themselves
# ---------------------------------------------------------------------------


class TestConfigurations:
    def test_supported_currencies(self) -> None:
        assert SUPPORTED_CURRENCIES == CURRENCIES

    @pytest.mark.parametrize("currency", CURRENCIES)
    def test_four_named_providers(self, currency: str) -> None:
        configs = get_provider_configs(currency)
        assert [c.provider_name for c in configs] == list(PROVIDER_NAMES)
        assert all(isinstance(c, ProviderConfig) for c in configs)

    @pytest.mark.parametrize("currency", CURRENCIES)
    def test_fee_currency_matches_requested_currency(self, currency: str) -> None:
        assert {c.fee_currency for c in get_provider_configs(currency)} == {currency}

    @pytest.mark.parametrize("currency", CURRENCIES)
    def test_values_are_the_approved_assumptions(self, currency: str) -> None:
        for config in get_provider_configs(currency):
            m, f, p, i = APPROVED_FEES[config.provider_name]
            assert (config.fx_markup, config.fixed_fee) == (Decimal(m), Decimal(f))
            assert (config.percentage_fee, config.intermediary_fee) == (Decimal(p), Decimal(i))
            for value in (config.fx_markup, config.fixed_fee,
                          config.percentage_fee, config.intermediary_fee):
                assert type(value) is Decimal

    def test_fixed_fees_are_not_converted_between_currencies(self) -> None:
        """EUR 15 stays 15 in EUR; it is not USD 15 converted to EUR."""
        fixed = {cur: [c.fixed_fee for c in get_provider_configs(cur)] for cur in CURRENCIES}
        assert fixed["EUR"] == fixed["GBP"] == fixed["SGD"] == fixed["USD"]

    def test_each_call_returns_new_objects(self) -> None:
        first = get_provider_configs("USD")
        first.clear()
        assert len(get_provider_configs("USD")) == 4

    def test_module_source_has_no_float_literals(self) -> None:
        tree = ast.parse(inspect.getsource(provider_configs))
        floats = [n for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, float)]
        assert floats == []


# ---------------------------------------------------------------------------
# Rejected currencies
# ---------------------------------------------------------------------------


class TestUnsupportedCurrencies:
    @pytest.mark.parametrize("currency", ["JPY", "INR", "AED", "CHF"])
    def test_unsupported_currency(self, currency: str) -> None:
        with pytest.raises(ValueError, match="No provider configurations for currency"):
            get_provider_configs(currency)

    @pytest.mark.parametrize("currency", ["usd", "Eur", "US", "USDD", " USD", "", "U$D", "12A"])
    def test_malformed_currency_code(self, currency: str) -> None:
        with pytest.raises(ValueError, match="three-letter uppercase currency code"):
            get_provider_configs(currency)

    @pytest.mark.parametrize("currency", [None, 840, b"USD"])
    def test_non_text_currency(self, currency: object) -> None:
        with pytest.raises(ValueError, match="three-letter uppercase currency code"):
            get_provider_configs(currency)  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# Use with the cost engine
# ---------------------------------------------------------------------------


class TestWithCostEngine:
    @pytest.mark.parametrize("currency", CURRENCIES)
    def test_invoice_accepts_its_currency_configs(self, currency: str) -> None:
        comparison = compare(currency)
        assert comparison.currency == currency
        assert sorted(by_name(comparison)) == sorted(PROVIDER_NAMES)

    @pytest.mark.parametrize("currency", CURRENCIES)
    def test_each_provider_prices_on_its_own(self, currency: str) -> None:
        for config in get_provider_configs(currency):
            quote = calculate_payment_cost(invoice(currency), config, RATES[currency], TAX)
            assert isinstance(quote, CostQuote)
            assert quote.provider_name == config.provider_name

    @pytest.mark.parametrize("currency", CURRENCIES)
    def test_results_are_valid_cost_quotes(self, currency: str) -> None:
        for quote in compare(currency).quotes:
            assert isinstance(quote, CostQuote)
            assert quote.invoice_currency == currency
            assert quote.invoice_amount == AMOUNT
            assert quote.mid_market_rate == RATES[currency]
            for name in INR_FIELDS:
                value = getattr(quote, name)
                assert type(value) is Decimal, name
                assert value.as_tuple().exponent == -2, name  # two decimal places
                assert value >= 0, name
            assert type(quote.true_cost_percentage) is Decimal
            assert quote.true_cost_percentage.as_tuple().exponent == -4

    @pytest.mark.parametrize("currency", CURRENCIES)
    def test_outlay_is_principal_plus_cost(self, currency: str) -> None:
        for quote in compare(currency).quotes:
            principal = quote.invoice_amount * quote.mid_market_rate
            expected = (principal + quote.total_additional_cost_inr).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            assert quote.total_rupee_outlay == expected

    @pytest.mark.parametrize("currency", CURRENCIES)
    def test_cheapest_and_most_expensive(self, currency: str) -> None:
        comparison = compare(currency)
        costs = {n: Decimal(v[5]) for n, v in EXPECTED[currency].items()}
        assert comparison.cheapest_provider == min(costs, key=costs.__getitem__) == "Provider A"
        assert comparison.most_expensive_provider == max(costs, key=costs.__getitem__) == "Provider B"
        assert [q.provider_name for q in comparison.quotes] == sorted(costs, key=costs.__getitem__)

    @pytest.mark.parametrize("currency", ["EUR", "GBP", "SGD"])
    def test_mismatched_fee_currency_still_rejected(self, currency: str) -> None:
        with pytest.raises(ValueError, match="must match the invoice currency"):
            compare_routes(invoice(currency), get_provider_configs("USD"), RATES[currency], TAX)
        wrong = replace(get_provider_configs(currency)[0], fee_currency="USD")
        with pytest.raises(ValueError, match="must match the invoice currency"):
            calculate_payment_cost(invoice(currency), wrong, RATES[currency], TAX)

    def test_existing_usd_results_unchanged(self) -> None:
        """The USD 12,000 at ₹83 example from docs/cost_engine.md section 15."""
        comparison = compare_routes(
            invoice("USD", Decimal("12000")), get_provider_configs("USD"), Decimal("83"), TAX
        )
        assert {n: q.total_additional_cost_inr for n, q in by_name(comparison).items()} == {
            "Bank Wire": Decimal("17044.88"),
            "Provider A": Decimal("12944.68"),
            "Provider B": Decimal("9435.44"),
            "Provider C": Decimal("10481.24"),
        }
        assert comparison.cheapest_provider == "Provider B"


# ---------------------------------------------------------------------------
# Worked examples: 1,000 units, 18% tax, every provider and currency
# ---------------------------------------------------------------------------


class TestWorkedExamples:
    def test_usd_provider_a(self) -> None:
        quote = by_name(compare("USD"))["Provider A"]
        assert quote.invoice_amount * quote.mid_market_rate == Decimal("83000")
        assert quote.fx_markup_cost_inr == Decimal("83.00")
        assert quote.fixed_fee_inr == Decimal("166.00")
        assert quote.percentage_fee_inr == Decimal("830.00")
        assert quote.intermediary_fee_inr == Decimal("0.00")
        assert quote.tax_amount_inr == Decimal("179.28")
        assert quote.total_additional_cost_inr == Decimal("1258.28")
        assert quote.total_rupee_outlay == Decimal("84258.28")

    @pytest.mark.parametrize(
        ("currency", "name"),
        [(c, n) for c in CURRENCIES for n in PROVIDER_NAMES],
    )
    def test_every_provider_every_currency(self, currency: str, name: str) -> None:
        quote = by_name(compare(currency))[name]
        actual = tuple(getattr(quote, f) for f in EXPECTED_FIELDS)
        assert actual == tuple(Decimal(v) for v in EXPECTED[currency][name])
        # Exact Decimal text too, so 1350.00 and 1350.0 would not both pass.
        assert tuple(str(v) for v in actual) == EXPECTED[currency][name]

    def test_cost_quote_fields_unchanged(self) -> None:
        assert [f.name for f in fields(CostQuote)] == [
            "provider_name", "invoice_amount", "invoice_currency", "mid_market_rate",
            "fx_markup_cost_inr", "fixed_fee_inr", "percentage_fee_inr",
            "intermediary_fee_inr", "tax_amount_inr", "total_fee_cost_inr",
            "total_additional_cost_inr", "total_rupee_outlay", "true_cost_percentage",
        ]
