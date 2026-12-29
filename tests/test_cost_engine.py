"""Tests for the CrossBorder IQ cost engine (Backend A, Module 1).

Run from the repository root:

    python -m pytest tests/test_cost_engine.py -v

The provider configurations below are fictional development examples,
not real provider pricing.
"""

from __future__ import annotations

import ast
import decimal
import inspect
from dataclasses import replace
from decimal import ROUND_HALF_UP, Decimal, localcontext

import pytest

from backend import cost_engine
from backend.cost_engine import (
    calculate_fx_markup_cost,
    calculate_payment_cost,
    calculate_true_cost_percentage,
    compare_routes,
    validate_exchange_rate,
    validate_invoice,
    validate_provider,
    validate_tax_rate,
)
from backend.cost_models import CostComparison, CostQuote, Invoice, ProviderConfig

RATE = Decimal("83")
TAX = Decimal("0.18")


# ---------------------------------------------------------------------------
# Fixtures and helpers
# ---------------------------------------------------------------------------


def make_provider(
    name: str,
    fx_markup: str,
    fixed_fee: str,
    percentage_fee: str,
    intermediary_fee: str,
    fee_currency: str = "USD",
) -> ProviderConfig:
    return ProviderConfig(
        provider_name=name,
        fx_markup=Decimal(fx_markup),
        fixed_fee=Decimal(fixed_fee),
        percentage_fee=Decimal(percentage_fee),
        intermediary_fee=Decimal(intermediary_fee),
        fee_currency=fee_currency,
    )


def make_invoice(amount: str = "12000", currency: str = "USD") -> Invoice:
    return Invoice(invoice_id="INV001", amount=Decimal(amount), currency=currency)


@pytest.fixture
def providers() -> list[ProviderConfig]:
    """The illustrative (fictional) provider configurations from the spec."""
    return [
        make_provider("Bank Wire", "0.012", "15", "0.001", "25"),
        make_provider("Provider A", "0.001", "2", "0.01", "0"),
        make_provider("Provider B", "0.002", "70", "0.0005", "0"),
        make_provider("Provider C", "0.006", "10", "0.003", "0"),
    ]


def by_name(comparison: CostComparison) -> dict[str, CostQuote]:
    return {q.provider_name: q for q in comparison.quotes}


def reference_cost(a, r, m, f, i, p, t) -> Decimal:
    """Independent implementation of the approved formula (exact)."""
    with localcontext() as ctx:
        ctx.prec = 60
        return a * r * m + (1 + t) * r * (f + i + p * a)


# ---------------------------------------------------------------------------
# Group A: normal calculation, USD 12,000
# ---------------------------------------------------------------------------

EXPECTED_12000 = {
    "Bank Wire": Decimal("17044.88"),
    "Provider A": Decimal("12944.68"),
    "Provider B": Decimal("9435.44"),
    "Provider C": Decimal("10481.24"),
}


class TestNormalInvoice:
    @pytest.mark.parametrize("name, expected", EXPECTED_12000.items())
    def test_total_additional_cost(self, providers, name, expected):
        comparison = compare_routes(make_invoice("12000"), providers, RATE, TAX)
        assert by_name(comparison)[name].total_additional_cost_inr == expected

    def test_ranking(self, providers):
        comparison = compare_routes(make_invoice("12000"), providers, RATE, TAX)
        assert [q.provider_name for q in comparison.quotes] == [
            "Provider B",
            "Provider C",
            "Provider A",
            "Bank Wire",
        ]
        assert comparison.cheapest_provider == "Provider B"
        assert comparison.most_expensive_provider == "Bank Wire"

    def test_full_breakdown_bank_wire(self, providers):
        # A=12000, r=83, m=0.012, F=15, I=25, p=0.001, t=0.18
        quote = calculate_payment_cost(make_invoice("12000"), providers[0], RATE, TAX)
        assert quote.fx_markup_cost_inr == Decimal("11952.00")  # 12000*83*0.012
        assert quote.fixed_fee_inr == Decimal("1245.00")  # 15*83
        assert quote.percentage_fee_inr == Decimal("996.00")  # 12*83
        assert quote.intermediary_fee_inr == Decimal("2075.00")  # 25*83
        assert quote.tax_amount_inr == Decimal("776.88")  # 0.18*4316
        assert quote.total_fee_cost_inr == Decimal("5092.88")  # 4316+776.88
        assert quote.total_additional_cost_inr == Decimal("17044.88")
        assert quote.total_rupee_outlay == Decimal("1013044.88")  # 996000+17044.88
        assert quote.true_cost_percentage == Decimal("1.7113")  # 17044.88/996000*100

    def test_comparison_metadata(self, providers):
        comparison = compare_routes(make_invoice("12000"), providers, RATE, TAX)
        assert comparison.invoice_id == "INV001"
        assert comparison.currency == "USD"
        assert comparison.exchange_rate == RATE
        assert len(comparison.quotes) == 4
        assert isinstance(comparison.quotes, tuple)

    def test_does_not_mutate_input_list(self, providers):
        original = list(providers)
        compare_routes(make_invoice("12000"), providers, RATE, TAX)
        assert providers == original


# ---------------------------------------------------------------------------
# Group B: small invoice, USD 500 (ranking changes)
# ---------------------------------------------------------------------------

EXPECTED_500 = {
    "Bank Wire": Decimal("4464.57"),
    "Provider A": Decimal("727.08"),
    # Exact value is 6963.285; ROUND_HALF_UP gives 6963.29
    # (Python's default "banker's" rounding would give 6963.28).
    "Provider B": Decimal("6963.29"),
    "Provider C": Decimal("1375.31"),
}


class TestSmallInvoice:
    @pytest.mark.parametrize("name, expected", EXPECTED_500.items())
    def test_total_additional_cost(self, providers, name, expected):
        comparison = compare_routes(make_invoice("500"), providers, RATE, TAX)
        assert by_name(comparison)[name].total_additional_cost_inr == expected

    def test_ranking(self, providers):
        comparison = compare_routes(make_invoice("500"), providers, RATE, TAX)
        assert [q.provider_name for q in comparison.quotes] == [
            "Provider A",
            "Provider C",
            "Bank Wire",
            "Provider B",
        ]
        assert comparison.cheapest_provider == "Provider A"
        assert comparison.most_expensive_provider == "Provider B"

    def test_ranking_depends_on_invoice_size(self, providers):
        large = compare_routes(make_invoice("12000"), providers, RATE, TAX)
        small = compare_routes(make_invoice("500"), providers, RATE, TAX)
        assert large.cheapest_provider != small.cheapest_provider
        assert large.most_expensive_provider != small.most_expensive_provider

    def test_round_half_up(self, providers):
        quote = calculate_payment_cost(make_invoice("500"), providers[2], RATE, TAX)
        exact = reference_cost(
            Decimal("500"), RATE, Decimal("0.002"), Decimal("70"), Decimal("0"),
            Decimal("0.0005"), TAX,
        )
        assert exact == Decimal("6963.285")
        assert quote.total_additional_cost_inr == Decimal("6963.29")


# ---------------------------------------------------------------------------
# Group C: edge cases
# ---------------------------------------------------------------------------


class TestInvoiceValidation:
    def test_zero_amount(self, providers):
        with pytest.raises(ValueError, match="greater than zero"):
            compare_routes(make_invoice("0"), providers, RATE, TAX)

    def test_negative_amount(self, providers):
        with pytest.raises(ValueError, match="greater than zero"):
            compare_routes(make_invoice("-100"), providers, RATE, TAX)

    def test_missing_amount(self):
        with pytest.raises(ValueError, match="amount must be a Decimal"):
            Invoice(invoice_id="INV001", amount=None, currency="USD")  # type: ignore[arg-type]

    def test_float_amount_rejected(self):
        with pytest.raises(ValueError, match="Decimal"):
            Invoice(invoice_id="INV001", amount=12000.0, currency="USD")  # type: ignore[arg-type]

    def test_non_finite_amount_rejected(self):
        with pytest.raises(ValueError, match="finite"):
            Invoice(invoice_id="INV001", amount=Decimal("NaN"), currency="USD")

    def test_empty_invoice_id(self):
        with pytest.raises(ValueError, match="invoice_id"):
            validate_invoice(Invoice(invoice_id="  ", amount=Decimal("1"), currency="USD"))

    @pytest.mark.parametrize("code", ["usd", "US", "USDD", "U5D", "", " USD"])
    def test_invalid_currency_code(self, code):
        with pytest.raises(ValueError, match="three-letter uppercase"):
            validate_invoice(make_invoice(currency=code))

    def test_base_currency_must_be_inr(self):
        invoice = Invoice("INV001", Decimal("100"), "USD", base_currency="EUR")
        with pytest.raises(ValueError, match="Base currency must be INR"):
            validate_invoice(invoice)

    def test_inr_invoice_rejected(self):
        with pytest.raises(ValueError, match="foreign currency"):
            validate_invoice(make_invoice(currency="INR"))

    def test_not_an_invoice(self):
        with pytest.raises(ValueError, match="Invoice object"):
            validate_invoice({"amount": 100})  # type: ignore[arg-type]

    def test_valid_invoice_passes(self):
        validate_invoice(make_invoice())


class TestExchangeRateValidation:
    def test_missing_rate(self, providers):
        with pytest.raises(ValueError, match="exchange rate is missing"):
            compare_routes(make_invoice(), providers, None, TAX)  # type: ignore[arg-type]

    def test_zero_rate(self, providers):
        with pytest.raises(ValueError, match="greater than zero"):
            compare_routes(make_invoice(), providers, Decimal("0"), TAX)

    def test_negative_rate(self, providers):
        with pytest.raises(ValueError, match="greater than zero"):
            compare_routes(make_invoice(), providers, Decimal("-83"), TAX)

    def test_float_rate_rejected(self, providers):
        with pytest.raises(ValueError, match="Decimal"):
            compare_routes(make_invoice(), providers, 83.0, TAX)  # type: ignore[arg-type]

    def test_infinite_rate_rejected(self):
        with pytest.raises(ValueError, match="finite"):
            validate_exchange_rate(Decimal("Infinity"))


class TestTaxValidation:
    def test_zero_tax(self, providers):
        # Bank Wire @ 12000, no tax: 11952 + 4316 = 16268
        quote = calculate_payment_cost(make_invoice(), providers[0], RATE, Decimal("0"))
        assert quote.tax_amount_inr == Decimal("0.00")
        assert quote.total_additional_cost_inr == Decimal("16268.00")

    @pytest.mark.parametrize("bad", ["-0.01", "1.01", "18"])
    def test_invalid_tax_rate(self, providers, bad):
        with pytest.raises(ValueError, match="Tax rate must be a decimal from 0 to 1"):
            compare_routes(make_invoice(), providers, RATE, Decimal(bad))

    def test_missing_tax_rate(self):
        with pytest.raises(ValueError, match="Tax rate is missing"):
            validate_tax_rate(None)

    def test_float_tax_rejected(self):
        with pytest.raises(ValueError, match="Decimal"):
            validate_tax_rate(0.18)  # type: ignore[arg-type]


class TestProviderValidation:
    def test_zero_fx_markup(self):
        p = make_provider("P", "0", "10", "0.003", "0")
        quote = calculate_payment_cost(make_invoice(), p, RATE, TAX)
        assert quote.fx_markup_cost_inr == Decimal("0.00")
        # (1.18) * 83 * (10 + 36) = 4505.24
        assert quote.total_additional_cost_inr == Decimal("4505.24")

    def test_zero_fixed_fee(self):
        p = make_provider("P", "0.006", "0", "0.003", "0")
        quote = calculate_payment_cost(make_invoice(), p, RATE, TAX)
        assert quote.fixed_fee_inr == Decimal("0.00")
        # 5976 + 1.18 * 83 * 36 = 5976 + 3525.84
        assert quote.total_additional_cost_inr == Decimal("9501.84")

    def test_zero_percentage_fee(self):
        p = make_provider("P", "0.006", "10", "0", "0")
        quote = calculate_payment_cost(make_invoice(), p, RATE, TAX)
        assert quote.percentage_fee_inr == Decimal("0.00")
        # 5976 + 1.18 * 83 * 10 = 5976 + 979.40
        assert quote.total_additional_cost_inr == Decimal("6955.40")

    def test_zero_intermediary_fee(self, providers):
        no_intermediary = replace(providers[0], intermediary_fee=Decimal("0"))
        quote = calculate_payment_cost(make_invoice(), no_intermediary, RATE, TAX)
        assert quote.intermediary_fee_inr == Decimal("0.00")
        # 17044.88 - 1.18 * 83 * 25 = 17044.88 - 2448.50
        assert quote.total_additional_cost_inr == Decimal("14596.38")

    def test_all_zero_fees(self):
        p = make_provider("Free", "0", "0", "0", "0")
        quote = calculate_payment_cost(make_invoice(), p, RATE, TAX)
        assert quote.total_additional_cost_inr == Decimal("0.00")
        assert quote.true_cost_percentage == Decimal("0.0000")
        assert quote.total_rupee_outlay == Decimal("996000.00")

    def test_mismatched_fee_currency(self):
        p = make_provider("P", "0.01", "10", "0.01", "0", fee_currency="EUR")
        with pytest.raises(ValueError, match="must match the invoice currency"):
            validate_provider(p, "USD")

    def test_invalid_fee_currency_code(self):
        p = make_provider("P", "0.01", "10", "0.01", "0", fee_currency="usd")
        with pytest.raises(ValueError, match="three-letter uppercase"):
            validate_provider(p, "USD")

    @pytest.mark.parametrize(
        "field", ["fx_markup", "fixed_fee", "percentage_fee", "intermediary_fee"]
    )
    def test_negative_fees(self, providers, field):
        bad = replace(providers[0], **{field: Decimal("-0.01")})
        with pytest.raises(ValueError, match=f"{field} cannot be negative"):
            compare_routes(make_invoice(), [bad], RATE, TAX)

    @pytest.mark.parametrize("field", ["fx_markup", "percentage_fee"])
    def test_whole_percentage_mistake(self, providers, field):
        bad = replace(providers[0], **{field: Decimal("1")})
        with pytest.raises(ValueError, match="decimal below 1"):
            validate_provider(bad, "USD")

    def test_empty_provider_name(self):
        p = make_provider("   ", "0.01", "10", "0.01", "0")
        with pytest.raises(ValueError, match="provider_name must not be empty"):
            validate_provider(p, "USD")

    def test_float_fee_rejected(self):
        with pytest.raises(ValueError, match="fixed_fee must be a Decimal"):
            ProviderConfig("P", Decimal("0.01"), 10.0, Decimal("0"), Decimal("0"), "USD")  # type: ignore[arg-type]

    def test_not_a_provider(self):
        with pytest.raises(ValueError, match="ProviderConfig object"):
            validate_provider({"provider_name": "X"}, "USD")  # type: ignore[arg-type]


class TestProviderList:
    def test_empty_provider_list(self):
        with pytest.raises(ValueError, match="At least one provider"):
            compare_routes(make_invoice(), [], RATE, TAX)

    def test_none_provider_list(self):
        with pytest.raises(ValueError, match="list of ProviderConfig"):
            compare_routes(make_invoice(), None, RATE, TAX)  # type: ignore[arg-type]

    def test_duplicate_provider_names(self, providers):
        with pytest.raises(ValueError, match="Duplicate provider name"):
            compare_routes(make_invoice(), providers + [providers[1]], RATE, TAX)

    def test_duplicate_names_ignore_case_and_spaces(self, providers):
        twin = replace(providers[1], provider_name=" provider a ")
        with pytest.raises(ValueError, match="Duplicate provider name"):
            compare_routes(make_invoice(), providers + [twin], RATE, TAX)

    def test_single_provider(self, providers):
        comparison = compare_routes(make_invoice(), providers[:1], RATE, TAX)
        assert comparison.cheapest_provider == comparison.most_expensive_provider == "Bank Wire"

    def test_invalid_provider_in_list_rejects_whole_request(self, providers):
        bad = replace(providers[3], fixed_fee=Decimal("-1"))
        with pytest.raises(ValueError, match="Provider C: fixed_fee"):
            compare_routes(make_invoice(), providers[:3] + [bad], RATE, TAX)


class TestInvoiceSizeExtremes:
    def test_very_small_invoice(self, providers):
        # USD 0.01: fixed fees dominate, so cost is many times the invoice value.
        comparison = compare_routes(make_invoice("0.01"), providers, RATE, TAX)
        a = by_name(comparison)["Provider A"]
        # 0.01*83*0.001 + 1.18*83*(2 + 0.0001) = 0.00083 + 195.889794
        assert a.total_additional_cost_inr == Decimal("195.89")
        assert comparison.cheapest_provider == "Provider A"
        assert all(q.total_additional_cost_inr > 0 for q in comparison.quotes)

    def test_very_large_invoice(self, providers):
        amount = Decimal("1000000000000")  # USD 1 trillion
        comparison = compare_routes(make_invoice(str(amount)), providers, RATE, TAX)
        for quote, cfg in zip(
            sorted(comparison.quotes, key=lambda q: q.provider_name), providers
        ):
            exact = reference_cost(
                amount, RATE, cfg.fx_markup, cfg.fixed_fee, cfg.intermediary_fee,
                cfg.percentage_fee, TAX,
            )
            assert quote.total_additional_cost_inr == exact.quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
        # With huge amounts only the percentage parts matter.
        assert comparison.cheapest_provider == "Provider B"
        # 1e12*83*0.012 + 1.18*83*(15 + 25 + 1e9)
        # = 996,000,000,000 + 97,940,003,917.60
        assert by_name(comparison)["Bank Wire"].total_additional_cost_inr == Decimal(
            "1093940003917.60"
        )


class TestEqualCosts:
    def test_tie_broken_by_name(self):
        same = ("0.005", "10", "0.002", "5")
        zeta = make_provider("Zeta", *same)
        alpha = make_provider("Alpha", *same)
        comparison = compare_routes(make_invoice(), [zeta, alpha], RATE, TAX)
        assert comparison.quotes[0].total_additional_cost_inr == (
            comparison.quotes[1].total_additional_cost_inr
        )
        assert [q.provider_name for q in comparison.quotes] == ["Alpha", "Zeta"]

    def test_tie_order_independent_of_input_order(self):
        same = ("0.005", "10", "0.002", "5")
        names = ["Delta", "alpha", "Charlie", "Bravo"]
        forward = [make_provider(n, *same) for n in names]
        result_1 = compare_routes(make_invoice(), forward, RATE, TAX)
        result_2 = compare_routes(make_invoice(), list(reversed(forward)), RATE, TAX)
        expected = ["alpha", "Bravo", "Charlie", "Delta"]
        assert [q.provider_name for q in result_1.quotes] == expected
        assert [q.provider_name for q in result_2.quotes] == expected


class TestRankingPrecision:
    """Ranking must use unrounded costs, not the rounded display values."""

    def test_sub_paisa_difference_ranks_cheaper_first(self):
        # Unrounded costs: Alpha 100.004, Zeta 100.001. Both display as 100.00.
        # Zeta is cheaper by 0.003 INR, so it must rank first, even though
        # "Alpha" comes first alphabetically.
        alpha = make_provider("Alpha", "0", "100.004", "0", "0")
        zeta = make_provider("Zeta", "0", "100.001", "0", "0")
        invoice = make_invoice("1")
        for order in ([alpha, zeta], [zeta, alpha]):
            comparison = compare_routes(invoice, order, Decimal("1"), Decimal("0"))
            costs = [q.total_additional_cost_inr for q in comparison.quotes]
            assert costs == [Decimal("100.00"), Decimal("100.00")]
            assert [q.provider_name for q in comparison.quotes] == ["Zeta", "Alpha"]
            assert comparison.cheapest_provider == "Zeta"
            assert comparison.most_expensive_provider == "Alpha"

    def test_sub_paisa_difference_with_realistic_inputs(self):
        # USD 12,000 at 83, 18% tax. Fixed fees 10.0000 vs 10.00001 USD give
        # unrounded costs 10481.24 and 10481.2409794. Both round to 10481.24.
        aardvark = make_provider("Aardvark", "0.006", "10.00001", "0.003", "0")
        zebra = make_provider("Zebra", "0.006", "10", "0.003", "0")
        comparison = compare_routes(make_invoice(), [aardvark, zebra], RATE, TAX)
        assert by_name(comparison)["Aardvark"].total_additional_cost_inr == Decimal(
            "10481.24"
        )
        assert by_name(comparison)["Zebra"].total_additional_cost_inr == Decimal(
            "10481.24"
        )
        assert [q.provider_name for q in comparison.quotes] == ["Zebra", "Aardvark"]

    def test_genuinely_equal_unrounded_costs_use_name(self):
        # Different fee structures, identical unrounded cost:
        # a USD 10 fixed fee costs the same as a USD 10 intermediary fee.
        fixed = make_provider("beta", "0.006", "10", "0.003", "0")
        intermediary = make_provider("Alpha", "0.006", "0", "0.003", "10")
        comparison = compare_routes(make_invoice(), [fixed, intermediary], RATE, TAX)
        assert [q.provider_name for q in comparison.quotes] == ["Alpha", "beta"]

    def test_calculate_payment_cost_still_returns_rounded_quote(self, providers):
        quote = calculate_payment_cost(make_invoice("500"), providers[2], RATE, TAX)
        assert isinstance(quote, CostQuote)
        assert quote.total_additional_cost_inr == Decimal("6963.29")


# ---------------------------------------------------------------------------
# Group D: financial correctness
# ---------------------------------------------------------------------------


class TestFinancialCorrectness:
    def test_all_outputs_are_decimal(self, providers):
        comparison = compare_routes(make_invoice(), providers, RATE, TAX)
        assert isinstance(comparison.exchange_rate, Decimal)
        for quote in comparison.quotes:
            for field in (
                "invoice_amount", "mid_market_rate", "fx_markup_cost_inr",
                "fixed_fee_inr", "percentage_fee_inr", "intermediary_fee_inr",
                "tax_amount_inr", "total_fee_cost_inr", "total_additional_cost_inr",
                "total_rupee_outlay", "true_cost_percentage",
            ):
                assert type(getattr(quote, field)) is Decimal, field

    def test_engine_source_uses_no_floats(self):
        """No float literals or float() calls in the engine source."""
        tree = ast.parse(inspect.getsource(cost_engine))
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant):
                assert not isinstance(node.value, float), "float literal in engine"
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                assert node.func.id != "float", "float() call in engine"

    def test_rounding_precision(self, providers):
        comparison = compare_routes(make_invoice("500"), providers, RATE, TAX)
        for quote in comparison.quotes:
            assert quote.total_additional_cost_inr.as_tuple().exponent == -2
            assert quote.total_rupee_outlay.as_tuple().exponent == -2
            assert quote.true_cost_percentage.as_tuple().exponent == -4

    def test_no_premature_rounding(self):
        """Parts of 0.004 + 0.004 = 0.008 round to 0.01, not 0.00 + 0.00."""
        invoice = make_invoice("1")
        p = make_provider("P", "0.004", "0.004", "0", "0")
        quote = calculate_payment_cost(invoice, p, Decimal("1"), Decimal("0"))
        assert quote.fx_markup_cost_inr == Decimal("0.00")
        assert quote.fixed_fee_inr == Decimal("0.00")
        assert quote.total_additional_cost_inr == Decimal("0.01")

    def test_tax_applies_to_fees_only(self, providers):
        # Provider C @ 12000: fees = 83*(10 + 36) = 3818; tax = 18% of that.
        quote = calculate_payment_cost(make_invoice(), providers[3], RATE, TAX)
        assert quote.tax_amount_inr == Decimal("687.24")
        assert quote.fx_markup_cost_inr == Decimal("5976.00")  # untaxed
        assert quote.total_fee_cost_inr == Decimal("4505.24")
        assert quote.total_additional_cost_inr == Decimal("10481.24")

    def test_components_add_up(self, providers):
        for amount in ("12000", "500"):
            for cfg in providers:
                q = calculate_payment_cost(make_invoice(amount), cfg, RATE, TAX)
                fees = q.fixed_fee_inr + q.percentage_fee_inr + q.intermediary_fee_inr
                # Each part is rounded on its own, so allow at most one paisa.
                assert abs(fees + q.tax_amount_inr - q.total_fee_cost_inr) <= Decimal("0.01")
                assert abs(
                    q.fx_markup_cost_inr + q.total_fee_cost_inr - q.total_additional_cost_inr
                ) <= Decimal("0.01")

    @pytest.mark.parametrize(
        "amount, name, expected",
        [
            ("12000", "Provider B", Decimal("0.9473")),  # 9435.44/996000*100
            ("12000", "Provider A", Decimal("1.2997")),  # 12944.68/996000*100
            ("500", "Provider A", Decimal("1.7520")),  # 727.08/41500*100
            ("500", "Provider B", Decimal("16.7790")),  # 6963.285/41500*100
        ],
    )
    def test_true_cost_percentage(self, providers, amount, name, expected):
        comparison = compare_routes(make_invoice(amount), providers, RATE, TAX)
        assert by_name(comparison)[name].true_cost_percentage == expected

    @pytest.mark.parametrize(
        "amount, name, expected",
        [
            ("12000", "Provider B", Decimal("1005435.44")),  # 996000 + 9435.44
            ("500", "Provider A", Decimal("42227.08")),  # 41500 + 727.08
        ],
    )
    def test_total_rupee_outlay(self, providers, amount, name, expected):
        comparison = compare_routes(make_invoice(amount), providers, RATE, TAX)
        assert by_name(comparison)[name].total_rupee_outlay == expected

    def test_no_negative_costs(self, providers):
        for amount in ("0.01", "1", "500", "12000", "99999999"):
            comparison = compare_routes(make_invoice(amount), providers, RATE, TAX)
            for q in comparison.quotes:
                assert q.total_additional_cost_inr >= 0
                assert q.total_rupee_outlay > 0
                assert q.true_cost_percentage >= 0

    def test_deterministic_ranking(self, providers):
        first = compare_routes(make_invoice(), providers, RATE, TAX)
        for ordering in (list(reversed(providers)), providers[1:] + providers[:1]):
            again = compare_routes(make_invoice(), ordering, RATE, TAX)
            assert again == first

    def test_matches_reference_formula(self, providers):
        for amount in ("1", "500", "12000", "123456.78"):
            a = Decimal(amount)
            comparison = compare_routes(make_invoice(amount), providers, RATE, TAX)
            for cfg in providers:
                exact = reference_cost(
                    a, RATE, cfg.fx_markup, cfg.fixed_fee, cfg.intermediary_fee,
                    cfg.percentage_fee, TAX,
                )
                quote = by_name(comparison)[cfg.provider_name]
                assert quote.total_additional_cost_inr == exact.quantize(
                    Decimal("0.01"), rounding=ROUND_HALF_UP
                )

    def test_caller_decimal_context_is_ignored(self, providers):
        """A low-precision context set by the caller must not change results."""
        with localcontext() as ctx:
            ctx.prec = 3
            comparison = compare_routes(make_invoice(), providers, RATE, TAX)
        assert by_name(comparison)["Bank Wire"].total_additional_cost_inr == Decimal(
            "17044.88"
        )


class TestHelperFunctions:
    def test_calculate_fx_markup_cost_is_exact(self):
        assert calculate_fx_markup_cost(
            Decimal("12000"), RATE, Decimal("0.0015")
        ) == Decimal("1494.0000")

    def test_calculate_true_cost_percentage(self):
        assert calculate_true_cost_percentage(
            Decimal("17044.88"), Decimal("12000"), RATE
        ) == Decimal("1.7113")

    def test_true_cost_percentage_rejects_zero_invoice_value(self):
        with pytest.raises(ValueError, match="greater than zero"):
            calculate_true_cost_percentage(Decimal("10"), Decimal("0"), RATE)

    def test_models_are_immutable(self, providers):
        with pytest.raises(AttributeError):
            providers[0].fixed_fee = Decimal("0")  # type: ignore[misc]


# ---------------------------------------------------------------------------
# Regression tests for the PR #1 review findings
# ---------------------------------------------------------------------------


def _comparison_values(comparison: CostComparison) -> list[tuple[str, ...]]:
    """Every output value as text, so -0.00 and 0.00 would differ."""
    return [
        tuple(str(getattr(q, field)) for field in q.__dataclass_fields__)
        for q in comparison.quotes
    ]


class TestDecimalContextIsolation:
    """Finding 1: the caller's Decimal settings must not affect the engine."""

    def test_caller_inexact_trap_does_not_interfere(self, providers):
        expected = compare_routes(make_invoice(), providers, Decimal("83.17"), TAX)
        with localcontext() as ctx:
            ctx.traps[decimal.Inexact] = True
            ctx.traps[decimal.Rounded] = True
            result = compare_routes(make_invoice(), providers, Decimal("83.17"), TAX)
            quote = calculate_payment_cost(make_invoice(), providers[0], Decimal("83.17"), TAX)
            percent = calculate_true_cost_percentage(Decimal("1"), Decimal("3"), Decimal("7"))
        assert _comparison_values(result) == _comparison_values(expected)
        assert quote == expected.quotes[[q.provider_name for q in expected.quotes].index("Bank Wire")]
        assert percent == Decimal("4.7619")

    def test_other_caller_settings_do_not_interfere(self, providers):
        expected = compare_routes(make_invoice(), providers, RATE, TAX)
        with localcontext() as ctx:
            ctx.prec = 2
            ctx.rounding = decimal.ROUND_DOWN
            ctx.Emax = 3
            ctx.Emin = -3
            result = compare_routes(make_invoice(), providers, RATE, TAX)
        assert _comparison_values(result) == _comparison_values(expected)

    def test_caller_context_is_left_unchanged(self, providers):
        with localcontext() as ctx:
            ctx.prec = 7
            ctx.traps[decimal.Inexact] = True
            ctx.clear_flags()
            compare_routes(make_invoice(), providers, Decimal("83.17"), TAX)
            assert ctx.prec == 7
            assert ctx.traps[decimal.Inexact]
            assert not any(ctx.flags.values())


class TestOversizedInputs:
    """Finding 2: unprocessable numbers raise ValueError, not Decimal errors."""

    @pytest.mark.parametrize("amount", ["1E+47", "1E+49", "1E+999999"])
    def test_oversized_amount(self, providers, amount):
        invoice = make_invoice(amount)
        with pytest.raises(ValueError, match="too large to calculate"):
            calculate_payment_cost(invoice, providers[0], RATE, TAX)
        with pytest.raises(ValueError, match="too large to calculate"):
            compare_routes(invoice, providers, RATE, TAX)

    @pytest.mark.parametrize("rate", ["1E+60", "1E+999999"])
    def test_oversized_exchange_rate(self, providers, rate):
        with pytest.raises(ValueError, match="too large to calculate"):
            calculate_payment_cost(make_invoice(), providers[0], Decimal(rate), TAX)
        with pytest.raises(ValueError, match="too large to calculate"):
            compare_routes(make_invoice(), providers, Decimal(rate), TAX)

    def test_oversized_fee(self):
        provider = make_provider("Huge", "0", "1E+999999", "0", "0")
        with pytest.raises(ValueError, match="too large to calculate"):
            compare_routes(make_invoice(), [provider], RATE, TAX)

    def test_helpers_raise_value_error(self):
        with pytest.raises(ValueError, match="too large to calculate"):
            calculate_fx_markup_cost(Decimal("1E+999999"), RATE, Decimal("0.5"))
        with pytest.raises(ValueError, match="too large to calculate"):
            calculate_true_cost_percentage(Decimal("1E+999999"), Decimal("1E-999990"), RATE)

    def test_large_valid_invoice_still_works(self, providers):
        quote = calculate_payment_cost(make_invoice("1E+40"), providers[0], RATE, TAX)
        assert quote.total_rupee_outlay > 0


class TestNegativeZero:
    """Finding 3: results never show a negative zero such as -0.00."""

    def test_negative_zero_fees(self):
        provider = make_provider("Zero", "-0", "-0", "-0", "-0")
        comparison = compare_routes(make_invoice(), [provider], RATE, Decimal("-0"))
        quote = comparison.quotes[0]
        for field in (
            "fx_markup_cost_inr", "fixed_fee_inr", "percentage_fee_inr",
            "intermediary_fee_inr", "tax_amount_inr", "total_fee_cost_inr",
            "total_additional_cost_inr",
        ):
            value = getattr(quote, field)
            assert value == Decimal("0.00") and not value.is_signed(), field
            assert str(value) == "0.00", field
        assert str(quote.true_cost_percentage) == "0.0000"
        assert not quote.true_cost_percentage.is_signed()

    def test_negative_zero_mixed_with_real_fees(self):
        provider = make_provider("Mixed", "-0", "5", "-0", "-0")
        quote = calculate_payment_cost(make_invoice(), provider, RATE, TAX)
        assert str(quote.fx_markup_cost_inr) == "0.00"
        assert str(quote.percentage_fee_inr) == "0.00"
        assert quote.fixed_fee_inr == Decimal("415.00")

    def test_rounding_helpers_normalise_negative_zero(self):
        assert str(cost_engine._round_money(Decimal("-0.001"))) == "0.00"
        assert str(cost_engine._round_percent(Decimal("-0.00001"))) == "0.0000"
        assert cost_engine._round_money(Decimal("-0.005")) == Decimal("-0.01")
