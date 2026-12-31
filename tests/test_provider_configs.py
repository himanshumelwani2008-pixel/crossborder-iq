"""Tests for canonical provider pricing and currency conversion (Backend A).

Run from the repository root:

    python -m pytest tests/test_provider_configs.py -v

Pipeline under test: providers.json -> load_canonical_pricing ->
get_provider_configs (USD fees converted to the invoice currency) ->
compare_routes (unchanged cost engine).

Expected values are typed in here and were worked out separately with exact
fractions (``fractions.Fraction``), not with this project's code. All
provider fees are synthetic, and the exchange rates are illustrative test
fixtures, not live rates.
"""

from __future__ import annotations

import ast
import hashlib
import json
import re
from dataclasses import fields, replace
from decimal import ROUND_HALF_UP, Decimal
from fractions import Fraction
from pathlib import Path
from typing import Any

import pytest

from backend.cost_engine import calculate_payment_cost, compare_routes
from backend.cost_models import CostComparison, CostQuote, Invoice, ProviderConfig
from backend.provider_configs import (
    DEFAULT_PROVIDERS_PATH,
    PENDING_DATA_CONFIRMATION,
    PENDING_DATA_CONFIRMATION_CURRENCIES,
    PENDING_WRITTEN_APPROVAL,
    PENDING_WRITTEN_APPROVAL_CURRENCIES,
    PRICING_ENABLED_CURRENCIES,
    PROJECT_SUPPORTED_UNCONFIRMED,
    SUPPORTED_CURRENCIES,
    UNSUPPORTED,
    CanonicalPricing,
    CanonicalProvider,
    convert_usd_fee,
    get_canonical_provider,
    get_provider_configs,
    load_canonical_pricing,
    pricing_approval,
)
import backend.provider_configs as provider_configs_module

REPO_ROOT = Path(__file__).resolve().parent.parent
CANONICAL_PATH = REPO_ROOT / "crossborder-iq-data" / "07_synthetic_demo_data" / "providers.json"
#: SHA-256 of this repository's copy of providers.json, taken from branch
#: upload/crossborder-iq-2026-12-29 (commit 8e11df9). Not yet compared with
#: the official Data package; tests/test_route_quotes.py does that once
#: CROSSBORDER_DATA_DIR points at the verified, extracted package.
DATA_TEAM_SOURCE_SHA256 = "d974e36e7b82b39ec8fa37a14a17b21577eeba79c619fdeed195e84f1e7d0a74"
CURRENCIES = ("USD", "EUR", "GBP", "SGD", "JPY", "AED", "AUD", "CAD")
NON_USD = CURRENCIES[1:]
#: Currencies whose provider pricing get_provider_configs produces (a
#: project decision; no currency has explicit Data-team pricing approval).
ENABLED = ("USD", "EUR", "JPY")
#: Supported by the conversion, but pricing disabled until explicit written
#: Data-team confirmation: get_provider_configs refuses them.
DISABLED = ("GBP", "SGD", "AED", "AUD", "CAD")
#: Invoice amount per currency: 1,000 units, or ¥150,000 for JPY.
AMOUNTS = {c: Decimal("1000") for c in CURRENCIES} | {"JPY": Decimal("150000")}
#: Illustrative rates, INR per 1 unit of each currency. Test fixtures only.
RATES = {
    "USD": Decimal("83"), "EUR": Decimal("90"), "GBP": Decimal("105"),
    "SGD": Decimal("62"), "JPY": Decimal("0.55"),
    "AED": Decimal("22.6"), "AUD": Decimal("54"), "CAD": Decimal("61"),
}
USD_INR = RATES["USD"]

# The canonical values as written in providers.json, typed in for assertions:
# provider_id: (name, fx_markup, fixed_fee_usd, percentage_fee, intermediary_charge_usd)
CANONICAL = {
    "BANK": ("Bank wire", "0.018", "15", "0.001", "20"),
    "PROV_A": ("Provider A", "0.006", "5", "0.004", "0"),
    "PROV_B": ("Provider B", "0.014", "0", "0", "0"),
    "PROV_C": ("Provider C", "0.004", "30", "0.002", "10"),
}
NAMES = tuple(v[0] for v in CANONICAL.values())

# Results for a 1,000-unit invoice (¥150,000 for JPY) at the canonical 18% tax, worked out with
# exact fractions from the approved formula and the conversion
# fee × (USD/INR ÷ invoice/INR). Columns: FX markup, fixed fee, percentage
# fee, intermediary fee, tax, total additional cost, total rupee outlay
# (all INR) and true cost %.
EXPECTED = {
    "USD": {  # rate 83
        "Bank wire": ("1494.00", "1245.00", "83.00", "1660.00", "537.84", "5019.84", "88019.84", "6.0480"),
        "Provider A": ("498.00", "415.00", "332.00", "0.00", "134.46", "1379.46", "84379.46", "1.6620"),
        "Provider B": ("1162.00", "0.00", "0.00", "0.00", "0.00", "1162.00", "84162.00", "1.4000"),
        "Provider C": ("332.00", "2490.00", "166.00", "830.00", "627.48", "4445.48", "87445.48", "5.3560"),
    },
    "EUR": {  # rate 90
        "Bank wire": ("1620.00", "1245.00", "90.00", "1660.00", "539.10", "5154.10", "95154.10", "5.7268"),
        "Provider A": ("540.00", "415.00", "360.00", "0.00", "139.50", "1454.50", "91454.50", "1.6161"),
        "Provider B": ("1260.00", "0.00", "0.00", "0.00", "0.00", "1260.00", "91260.00", "1.4000"),
        "Provider C": ("360.00", "2490.00", "180.00", "830.00", "630.00", "4490.00", "94490.00", "4.9889"),
    },
    "GBP": {  # rate 105
        "Bank wire": ("1890.00", "1245.00", "105.00", "1660.00", "541.80", "5441.80", "110441.80", "5.1827"),
        "Provider A": ("630.00", "415.00", "420.00", "0.00", "150.30", "1615.30", "106615.30", "1.5384"),
        "Provider B": ("1470.00", "0.00", "0.00", "0.00", "0.00", "1470.00", "106470.00", "1.4000"),
        "Provider C": ("420.00", "2490.00", "210.00", "830.00", "635.40", "4585.40", "109585.40", "4.3670"),
    },
    "SGD": {  # rate 62
        "Bank wire": ("1116.00", "1245.00", "62.00", "1660.00", "534.06", "4617.06", "66617.06", "7.4469"),
        "Provider A": ("372.00", "415.00", "248.00", "0.00", "119.34", "1154.34", "63154.34", "1.8618"),
        "Provider B": ("868.00", "0.00", "0.00", "0.00", "0.00", "868.00", "62868.00", "1.4000"),
        "Provider C": ("248.00", "2490.00", "124.00", "830.00", "619.92", "4311.92", "66311.92", "6.9547"),
    },
    "JPY": {  # rate 0.55, amount ¥150,000
        "Bank wire": ("1485.00", "1245.00", "82.50", "1660.00", "537.75", "5010.25", "87510.25", "6.0730"),
        "Provider A": ("495.00", "415.00", "330.00", "0.00", "134.10", "1374.10", "83874.10", "1.6656"),
        "Provider B": ("1155.00", "0.00", "0.00", "0.00", "0.00", "1155.00", "83655.00", "1.4000"),
        "Provider C": ("330.00", "2490.00", "165.00", "830.00", "627.30", "4442.30", "86942.30", "5.3846"),
    },
    "AED": {  # rate 22.6: the small principal makes Provider C dearer than Bank wire
        "Bank wire": ("406.80", "1245.00", "22.60", "1660.00", "526.97", "3861.37", "26461.37", "17.0857"),
        "Provider A": ("135.60", "415.00", "90.40", "0.00", "90.97", "731.97", "23331.97", "3.2388"),
        "Provider B": ("316.40", "0.00", "0.00", "0.00", "0.00", "316.40", "22916.40", "1.4000"),
        "Provider C": ("90.40", "2490.00", "45.20", "830.00", "605.74", "4061.34", "26661.34", "17.9705"),
    },
    "AUD": {  # rate 54
        "Bank wire": ("972.00", "1245.00", "54.00", "1660.00", "532.62", "4463.62", "58463.62", "8.2660"),
        "Provider A": ("324.00", "415.00", "216.00", "0.00", "113.58", "1068.58", "55068.58", "1.9789"),
        "Provider B": ("756.00", "0.00", "0.00", "0.00", "0.00", "756.00", "54756.00", "1.4000"),
        "Provider C": ("216.00", "2490.00", "108.00", "830.00", "617.04", "4261.04", "58261.04", "7.8908"),
    },
    "CAD": {  # rate 61
        "Bank wire": ("1098.00", "1245.00", "61.00", "1660.00", "533.88", "4597.88", "65597.88", "7.5375"),
        "Provider A": ("366.00", "415.00", "244.00", "0.00", "118.62", "1143.62", "62143.62", "1.8748"),
        "Provider B": ("854.00", "0.00", "0.00", "0.00", "0.00", "854.00", "61854.00", "1.4000"),
        "Provider C": ("244.00", "2490.00", "122.00", "830.00", "619.56", "4305.56", "65305.56", "7.0583"),
    },
}
#: Most expensive provider per currency, read off the table above.
MOST_EXPENSIVE = {c: "Bank wire" for c in CURRENCIES} | {"AED": "Provider C"}

# Rows copied from the Data team's synthetic payments
# (07_synthetic_demo_data/payments.csv on upload/crossborder-iq-2026-12-29),
# computed by the Data team, not by this code: payment_id, provider_id,
# amount, currency, mid_market_rate, usd_inr_rate, fx_markup_cost_inr,
# fees_incl_gst_inr, total_cost_inr, total_debit_inr.
DATA_TEAM_PAYMENTS = [
    ("PAY0001", "PROV_A", "3386.7", "USD", "88.72", "88.72", "1802.81", "1941.66", "3744.47", "304212.49"),
    ("PAY0004", "BANK", "4332.95", "USD", "88.78", "88.78", "6924.23", "4120.54", "11044.76", "395724.06"),
    ("PAY0002", "BANK", "2214.31", "EUR", "104.015476", "88.72", "4145.81", "3935.92", "8081.72", "238404.23"),
    ("PAY0007", "PROV_A", "3072.74", "EUR", "103.535972", "88.75", "1908.83", "2025.24", "3934.08", "322073.2"),
    ("PAY0021", "PROV_B", "1786.8", "EUR", "102.209531", "88.77", "2556.79", "0.0", "2556.79", "185184.78"),
    ("PAY0008", "BANK", "2680100.0", "JPY", "0.588099", "88.75", "28370.95", "5525.25", "33896.2", "1610060.33"),
    ("PAY0012", "PROV_C", "2152100.0", "JPY", "0.58119", "88.8", "5003.12", "7143.2", "12146.31", "1262925.31"),
    ("PAY0018", "PROV_B", "1113200.0", "JPY", "0.574297", "87.81", "8950.3", "0.0", "8950.3", "648257.72"),
]
EXPECTED_FIELDS = (
    "fx_markup_cost_inr", "fixed_fee_inr", "percentage_fee_inr", "intermediary_fee_inr",
    "tax_amount_inr", "total_additional_cost_inr", "total_rupee_outlay", "true_cost_percentage",
)
INR_FIELDS = EXPECTED_FIELDS[:7] + ("total_fee_cost_inr",)


def configs(currency: str) -> list[ProviderConfig]:
    """Provider configs for ``currency`` at the fixture rates.

    For GBP, SGD, AED, AUD and CAD, ``get_provider_configs`` refuses to
    produce pricing until the Data team confirms it (``TestPricingEnabled``).
    Their rows still check the conversion formula and the engine: the
    configs are built here from ``convert_usd_fee`` exactly as
    ``get_provider_configs`` would build them once enabled. They are
    hypothetical, never served.
    """
    if currency in ENABLED:
        return get_provider_configs(currency, usd_inr_rate=USD_INR, invoice_inr_rate=RATES[currency])
    return [
        ProviderConfig(
            provider_name=p.provider_name,
            fx_markup=p.fx_markup,
            fixed_fee=convert_usd_fee(p.fixed_fee_usd, USD_INR, RATES[currency]),
            percentage_fee=p.percentage_fee,
            intermediary_fee=convert_usd_fee(p.intermediary_fee_usd, USD_INR, RATES[currency]),
            fee_currency=currency,
            provider_id=p.provider_id,
        )
        for p in load_canonical_pricing().providers
    ]


def compare(currency: str) -> CostComparison:
    return compare_routes(
        Invoice(f"INV-{currency}", AMOUNTS[currency], currency),
        configs(currency),
        RATES[currency],
        load_canonical_pricing().tax_rate,
    )


def by_name(comparison: CostComparison) -> dict[str, CostQuote]:
    return {q.provider_name: q for q in comparison.quotes}


def canonical_json() -> dict[str, Any]:
    """The canonical file as plain JSON data, for building broken variants."""
    data: dict[str, Any] = json.loads(CANONICAL_PATH.read_text(encoding="utf-8"))
    return data


def write_json(tmp_path: Path, data: Any) -> Path:
    path = tmp_path / "providers.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def close_to(value: Decimal, exact: Fraction) -> bool:
    """True if ``value`` equals ``exact`` to 45 significant digits."""
    return exact == 0 and value == 0 or abs(Fraction(value) - exact) <= abs(exact) * Fraction(1, 10**45)


# ---------------------------------------------------------------------------
# A. Loading the canonical file
# ---------------------------------------------------------------------------


class TestCanonicalLoading:
    def test_default_path_is_the_canonical_file(self) -> None:
        assert DEFAULT_PROVIDERS_PATH == CANONICAL_PATH
        assert CANONICAL_PATH.is_file()

    def test_loads_four_providers_with_usd_values(self) -> None:
        pricing = load_canonical_pricing()
        assert isinstance(pricing, CanonicalPricing)
        assert pricing.source == CANONICAL_PATH
        loaded = {
            p.provider_id: (p.provider_name, p.fx_markup, p.fixed_fee_usd,
                            p.percentage_fee, p.intermediary_fee_usd)
            for p in pricing.providers
        }
        assert loaded == {
            pid: (name, Decimal(m), Decimal(f), Decimal(p), Decimal(i))
            for pid, (name, m, f, p, i) in CANONICAL.items()
        }
        assert [p.provider_id for p in pricing.providers] == list(CANONICAL)

    def test_tax_rate_from_file(self) -> None:
        assert load_canonical_pricing().tax_rate == Decimal("0.18")

    def test_numbers_are_exact_decimals_not_floats(self) -> None:
        for p in load_canonical_pricing().providers:
            for value in (p.fx_markup, p.fixed_fee_usd, p.percentage_fee, p.intermediary_fee_usd):
                assert type(value) is Decimal
        # 0.018 read via float would not equal Decimal("0.018") exactly.
        assert load_canonical_pricing().providers[0].fx_markup == Decimal("0.018")

    def test_explicit_path_and_extra_fields_allowed(self, tmp_path: Path) -> None:
        data = canonical_json()
        data["providers"][0]["future_field"] = "ignored"
        pricing = load_canonical_pricing(write_json(tmp_path, data))
        assert len(pricing.providers) == 4

    def test_missing_file(self, tmp_path: Path) -> None:
        with pytest.raises(ValueError, match="not found"):
            load_canonical_pricing(tmp_path / "nope.json")

    @pytest.mark.parametrize("text", ["{", "", "[1, 2", "{'single': 'quotes'}"])
    def test_malformed_json(self, tmp_path: Path, text: str) -> None:
        path = tmp_path / "providers.json"
        path.write_text(text, encoding="utf-8")
        with pytest.raises(ValueError, match="not valid JSON"):
            load_canonical_pricing(path)

    @pytest.mark.parametrize(
        "field",
        ["provider_id", "name", "fx_markup", "fixed_fee_usd", "percentage_fee", "intermediary_charge_usd"],
    )
    def test_missing_provider_field(self, tmp_path: Path, field: str) -> None:
        data = canonical_json()
        del data["providers"][2][field]
        with pytest.raises(ValueError, match=f"missing required field '{field}'"):
            load_canonical_pricing(write_json(tmp_path, data))

    def test_missing_tax_rate(self, tmp_path: Path) -> None:
        data = canonical_json()
        del data["gst_rate_on_fees"]
        with pytest.raises(ValueError, match="gst_rate_on_fees"):
            load_canonical_pricing(write_json(tmp_path, data))

    @pytest.mark.parametrize("providers", [None, [], {}, "x"])
    def test_missing_or_empty_provider_list(self, tmp_path: Path, providers: Any) -> None:
        data = canonical_json()
        data["providers"] = providers
        with pytest.raises(ValueError, match="'providers' must be a non-empty list"):
            load_canonical_pricing(write_json(tmp_path, data))

    def test_top_level_must_be_object(self, tmp_path: Path) -> None:
        with pytest.raises(ValueError, match="top level must be a JSON object"):
            load_canonical_pricing(write_json(tmp_path, [1, 2]))

    def test_duplicate_provider_name(self, tmp_path: Path) -> None:
        data = canonical_json()
        data["providers"][3]["name"] = "provider a"
        with pytest.raises(ValueError, match="duplicate provider name"):
            load_canonical_pricing(write_json(tmp_path, data))

    @pytest.mark.parametrize("field", ["name", "provider_id"])
    @pytest.mark.parametrize("value", [" Bank wire", "Bank wire ", " BANK"])
    def test_identity_never_trimmed(self, tmp_path: Path, field: str, value: str) -> None:
        data = canonical_json()
        data["providers"][0][field] = value
        with pytest.raises(ValueError, match="leading or trailing spaces"):
            load_canonical_pricing(write_json(tmp_path, data))

    @pytest.mark.parametrize("value", ["PROV A", "PROV/A", "_A", "Prov\tA"])
    def test_provider_id_format(self, tmp_path: Path, value: str) -> None:
        data = canonical_json()
        data["providers"][1]["provider_id"] = value
        with pytest.raises(ValueError, match="provider_id must use only letters"):
            load_canonical_pricing(write_json(tmp_path, data))

    def test_duplicate_provider_id_ignoring_case(self, tmp_path: Path) -> None:
        data = canonical_json()
        data["providers"][3]["provider_id"] = "prov_a"
        with pytest.raises(ValueError, match="duplicate provider_id 'prov_a'"):
            load_canonical_pricing(write_json(tmp_path, data))

    @pytest.mark.parametrize("field", ["fixed_fee_usd", "intermediary_charge_usd", "fx_markup", "percentage_fee"])
    def test_provider_without_pricing_is_rejected(self, tmp_path: Path, field: str) -> None:
        """Missing pricing is never filled in from another provider or a default."""
        data = canonical_json()
        data["providers"][0][field] = None
        with pytest.raises(ValueError, match=f"provider 'Bank wire': {field} must be a number"):
            load_canonical_pricing(write_json(tmp_path, data))

    def test_duplicate_provider_id(self, tmp_path: Path) -> None:
        data = canonical_json()
        data["providers"][3]["provider_id"] = "PROV_A"
        with pytest.raises(ValueError, match="duplicate provider_id"):
            load_canonical_pricing(write_json(tmp_path, data))

    def test_duplicate_json_key(self, tmp_path: Path) -> None:
        path = tmp_path / "providers.json"
        path.write_text('{"gst_rate_on_fees": 0.18, "gst_rate_on_fees": 0.5, "providers": []}')
        with pytest.raises(ValueError, match="duplicate key"):
            load_canonical_pricing(path)

    @pytest.mark.parametrize(
        ("field", "value", "message"),
        [
            ("fixed_fee_usd", "15", "must be a number"),
            ("fixed_fee_usd", True, "must be a number"),
            ("fixed_fee_usd", None, "must be a number"),
            ("fixed_fee_usd", -1, "cannot be negative"),
            ("intermediary_charge_usd", [20], "must be a number"),
            ("fx_markup", 1, "below 1"),
            ("fx_markup", 1.5, "below 1"),
            ("percentage_fee", -0.001, "cannot be negative"),
            ("name", "  ", "non-empty text"),
            ("provider_id", 7, "non-empty text"),
        ],
    )
    def test_invalid_values(self, tmp_path: Path, field: str, value: Any, message: str) -> None:
        data = canonical_json()
        data["providers"][1][field] = value
        with pytest.raises(ValueError, match=message):
            load_canonical_pricing(write_json(tmp_path, data))

    @pytest.mark.parametrize("literal", ["NaN", "Infinity", "-Infinity"])
    def test_non_finite_json_numbers(self, tmp_path: Path, literal: str) -> None:
        text = CANONICAL_PATH.read_text(encoding="utf-8").replace('"fixed_fee_usd": 5', f'"fixed_fee_usd": {literal}')
        assert literal in text
        path = tmp_path / "providers.json"
        path.write_text(text, encoding="utf-8")
        with pytest.raises(ValueError, match="finite number"):
            load_canonical_pricing(path)

    def test_tax_rate_above_one(self, tmp_path: Path) -> None:
        data = canonical_json()
        data["gst_rate_on_fees"] = 18
        with pytest.raises(ValueError, match="from 0 to 1"):
            load_canonical_pricing(write_json(tmp_path, data))


# ---------------------------------------------------------------------------
# Currency codes
# ---------------------------------------------------------------------------


class TestCurrencyCodes:
    def test_supported(self) -> None:
        assert SUPPORTED_CURRENCIES == CURRENCIES

    # CNY, CHF and HKD appear in the Data team's FX files but not in its
    # invoices; INR is the payer's own currency.
    @pytest.mark.parametrize("currency", ["CNY", "CHF", "HKD", "INR"])
    def test_unsupported_currency(self, currency: str) -> None:
        with pytest.raises(ValueError, match="Unsupported currency .*USD, EUR, GBP, SGD, JPY, AED, AUD, CAD"):
            get_provider_configs(currency, usd_inr_rate=USD_INR, invoice_inr_rate=Decimal("1"))

    @pytest.mark.parametrize("currency", ["usd", "jpy", "Eur", "US", "USDD", " GBP", "", None, 840])
    def test_malformed_currency(self, currency: Any) -> None:
        with pytest.raises(ValueError, match="three-letter uppercase currency code"):
            get_provider_configs(currency, usd_inr_rate=USD_INR, invoice_inr_rate=Decimal("90"))


# ---------------------------------------------------------------------------
# B. USD invoices: no conversion
# ---------------------------------------------------------------------------


class TestUsdUnchanged:
    def test_usd_fees_unchanged(self) -> None:
        pricing = load_canonical_pricing()
        result = get_provider_configs("USD", usd_inr_rate=USD_INR)
        for canonical, config in zip(pricing.providers, result):
            assert config.fixed_fee == canonical.fixed_fee_usd
            assert config.intermediary_fee == canonical.intermediary_fee_usd
            assert str(config.fixed_fee) == str(canonical.fixed_fee_usd)  # same digits
            assert config.fee_currency == "USD"

    def test_usd_invoice_rate_optional_but_must_match(self) -> None:
        assert get_provider_configs("USD", usd_inr_rate=USD_INR) == get_provider_configs(
            "USD", usd_inr_rate=USD_INR, invoice_inr_rate=Decimal("83.00")
        )
        with pytest.raises(ValueError, match="two different values"):
            get_provider_configs("USD", usd_inr_rate=USD_INR, invoice_inr_rate=Decimal("90"))

    def test_usd_results_match_engine_with_canonical_values(self) -> None:
        """The config layer adds nothing for USD: same result as building configs by hand."""
        by_hand = [
            ProviderConfig(name, Decimal(m), Decimal(f), Decimal(p), Decimal(i), "USD", pid)
            for pid, (name, m, f, p, i) in CANONICAL.items()
        ]
        invoice = Invoice("X", Decimal("12000"), "USD")
        assert compare_routes(invoice, configs("USD"), USD_INR, Decimal("0.18")) == compare_routes(
            invoice, by_hand, USD_INR, Decimal("0.18")
        )


# ---------------------------------------------------------------------------
# C. Non-USD conversion
# ---------------------------------------------------------------------------


class TestConversion:
    @pytest.mark.parametrize("currency", NON_USD)
    def test_fixed_and_intermediary_fees_converted(self, currency: str) -> None:
        rate = Fraction(RATES[currency])
        for config in configs(currency):
            _, m, f, p, i = next(v for v in CANONICAL.values() if v[0] == config.provider_name)
            assert close_to(config.fixed_fee, Fraction(f) * Fraction(USD_INR) / rate)
            assert close_to(config.intermediary_fee, Fraction(i) * Fraction(USD_INR) / rate)
            # Rates are not amounts: never converted.
            assert config.fx_markup == Decimal(m)
            assert config.percentage_fee == Decimal(p)
            assert config.fee_currency == currency

    def test_worked_conversion_eur(self) -> None:
        bank = configs("EUR")[0]
        assert bank.fixed_fee.quantize(Decimal("0.000001")) == Decimal("13.833333")  # 15 × 83/90
        assert bank.intermediary_fee.quantize(Decimal("0.000001")) == Decimal("18.444444")  # 20 × 83/90

    def test_worked_conversion_jpy(self) -> None:
        bank = configs("JPY")[0]
        assert bank.fixed_fee.quantize(Decimal("0.0001")) == Decimal("2263.6364")  # 15 × 83/0.55
        assert bank.intermediary_fee.quantize(Decimal("0.0001")) == Decimal("3018.1818")  # 20 × 83/0.55
        assert bank.fee_currency == "JPY"

    def test_wrong_direction_regression_jpy(self) -> None:
        """USD 15 → JPY must be about ¥2,264, not 15 × 0.55/83 ≈ ¥0.10."""
        assert configs("JPY")[0].fixed_fee > Decimal("2000")

    def test_wrong_direction_regression(self) -> None:
        """USD 15 → EUR must be 15 × 83/90 = 13.83, not 15 × 90/83 = 16.27."""
        fee = configs("EUR")[0].fixed_fee
        assert fee < Decimal("15")  # EUR is worth more than USD at these rates
        assert not close_to(fee, Fraction(15) * Fraction(90) / Fraction(83))

    def test_inr_value_of_converted_fee_is_preserved(self) -> None:
        """A USD 15 fee costs ₹1,245 at ₹83/USD whatever the invoice currency, JPY included."""
        for currency in CURRENCIES:
            assert by_name(compare(currency))["Bank wire"].fixed_fee_inr == Decimal("1245.00")
            assert by_name(compare(currency))["Bank wire"].intermediary_fee_inr == Decimal("1660.00")

    def test_zero_fee_stays_plain_zero(self) -> None:
        assert str(convert_usd_fee(Decimal("0"), USD_INR, Decimal("90"))) == "0"

    def test_converted_fees_are_not_rounded(self) -> None:
        fee = configs("EUR")[0].fixed_fee
        assert len(fee.as_tuple().digits) == 50  # full working precision kept

    def test_not_converted_twice(self) -> None:
        """Passing converted configs to the engine converts to INR once only."""
        quote = by_name(compare("EUR"))["Provider C"]
        assert quote.fixed_fee_inr == Decimal("2490.00")  # USD 30 × 83, not × 83 × 83/90

    @pytest.mark.parametrize("currency", NON_USD)
    def test_all_four_providers(self, currency: str) -> None:
        assert [c.provider_name for c in configs(currency)] == list(NAMES)


# ---------------------------------------------------------------------------
# D. Exchange-rate validation
# ---------------------------------------------------------------------------


class TestRateValidation:
    @pytest.mark.parametrize("currency", ENABLED)
    def test_missing_usd_rate(self, currency: str) -> None:
        with pytest.raises(ValueError, match="USD/INR rate is missing"):
            get_provider_configs(currency, usd_inr_rate=None, invoice_inr_rate=RATES[currency])  # type: ignore[arg-type]

    @pytest.mark.parametrize("currency", ENABLED[1:])
    def test_missing_invoice_currency_rate(self, currency: str) -> None:
        with pytest.raises(ValueError, match=f"{currency}/INR rate is missing"):
            get_provider_configs(currency, usd_inr_rate=USD_INR)

    @pytest.mark.parametrize("bad", ["0", "-83", "-0", "NaN", "Infinity", "-Infinity", "sNaN"])
    def test_bad_rate_values(self, bad: str) -> None:
        with pytest.raises(ValueError, match="USD/INR rate must be"):
            get_provider_configs("EUR", usd_inr_rate=Decimal(bad), invoice_inr_rate=Decimal("90"))
        with pytest.raises(ValueError, match="EUR/INR rate must be"):
            get_provider_configs("EUR", usd_inr_rate=USD_INR, invoice_inr_rate=Decimal(bad))

    @pytest.mark.parametrize("bad", [83.0, 83, "83", True, [83]])
    def test_bad_rate_types(self, bad: Any) -> None:
        with pytest.raises(ValueError, match="must be a Decimal"):
            get_provider_configs("EUR", usd_inr_rate=bad, invoice_inr_rate=Decimal("90"))
        with pytest.raises(ValueError, match="must be a Decimal"):
            get_provider_configs("EUR", usd_inr_rate=USD_INR, invoice_inr_rate=bad)

    def test_convert_usd_fee_validates(self) -> None:
        with pytest.raises(ValueError, match="USD/INR rate must be greater than zero"):
            convert_usd_fee(Decimal("15"), Decimal("0"), Decimal("90"))
        with pytest.raises(ValueError, match="Invoice currency/INR rate is missing"):
            convert_usd_fee(Decimal("15"), USD_INR, None)  # type: ignore[arg-type]
        with pytest.raises(ValueError, match="fee_usd"):
            convert_usd_fee(Decimal("-1"), USD_INR, Decimal("90"))

    def test_invalid_pricing_argument(self) -> None:
        with pytest.raises(ValueError, match="CanonicalPricing"):
            get_provider_configs("USD", usd_inr_rate=USD_INR, pricing={"providers": []})  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# E. Cost engine integration, every currency and provider
# ---------------------------------------------------------------------------


class TestCostEngineIntegration:
    @pytest.mark.parametrize(("currency", "name"), [(c, n) for c in CURRENCIES for n in NAMES])
    def test_exact_breakdown(self, currency: str, name: str) -> None:
        quote = by_name(compare(currency))[name]
        actual = tuple(str(getattr(quote, f)) for f in EXPECTED_FIELDS)
        assert actual == EXPECTED[currency][name]

    @pytest.mark.parametrize("currency", CURRENCIES)
    def test_outlay_is_principal_plus_cost(self, currency: str) -> None:
        for quote in compare(currency).quotes:
            expected = (quote.invoice_amount * quote.mid_market_rate + quote.total_additional_cost_inr)
            assert quote.total_rupee_outlay == expected.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    @pytest.mark.parametrize("currency", CURRENCIES)
    def test_valid_quotes(self, currency: str) -> None:
        for quote in compare(currency).quotes:
            assert isinstance(quote, CostQuote)
            assert quote.invoice_currency == currency and quote.mid_market_rate == RATES[currency]
            for name in INR_FIELDS:
                value = getattr(quote, name)
                assert type(value) is Decimal and value.as_tuple().exponent == -2, name

    @pytest.mark.parametrize("currency", CURRENCIES)
    def test_ranking(self, currency: str) -> None:
        comparison = compare(currency)
        costs = {n: Decimal(v[5]) for n, v in EXPECTED[currency].items()}
        assert [q.provider_name for q in comparison.quotes] == sorted(costs, key=costs.__getitem__)
        assert comparison.cheapest_provider == "Provider B"
        assert comparison.most_expensive_provider == MOST_EXPENSIVE[currency]
        assert MOST_EXPENSIVE[currency] == max(costs, key=costs.__getitem__)

    @pytest.mark.parametrize("currency", CURRENCIES)
    def test_each_provider_prices_alone(self, currency: str) -> None:
        for config in configs(currency):
            quote = calculate_payment_cost(
                Invoice("X", AMOUNTS[currency], currency), config, RATES[currency], Decimal("0.18")
            )
            assert quote.total_additional_cost_inr == Decimal(EXPECTED[currency][config.provider_name][5])

    @pytest.mark.parametrize("currency", NON_USD)
    def test_engine_still_rejects_mismatched_fee_currency(self, currency: str) -> None:
        usd_configs = get_provider_configs("USD", usd_inr_rate=USD_INR)
        with pytest.raises(ValueError, match="must match the invoice currency"):
            compare_routes(Invoice("X", AMOUNTS[currency], currency), usd_configs, RATES[currency], Decimal("0.18"))
        wrong = replace(configs(currency)[0], fee_currency="USD")
        with pytest.raises(ValueError, match="must match the invoice currency"):
            calculate_payment_cost(Invoice("X", AMOUNTS[currency], currency), wrong, RATES[currency], Decimal("0.18"))

    @pytest.mark.parametrize("row", DATA_TEAM_PAYMENTS, ids=[r[0] for r in DATA_TEAM_PAYMENTS])
    def test_matches_data_team_payments(self, row: tuple[str, ...]) -> None:
        """Same results as the Data team's own synthetic payments, per-row rates."""
        pid, provider_id, amount, currency, rate, usd_rate, fx, fees, total, debit = row
        name = CANONICAL[provider_id][0]
        config = {c.provider_name: c for c in get_provider_configs(
            currency, usd_inr_rate=Decimal(usd_rate), invoice_inr_rate=Decimal(rate))}[name]
        quote = calculate_payment_cost(
            Invoice(pid, Decimal(amount), currency), config, Decimal(rate),
            load_canonical_pricing().tax_rate,
        )
        assert quote.fx_markup_cost_inr == Decimal(fx)
        assert quote.total_fee_cost_inr == Decimal(fees)
        assert quote.total_additional_cost_inr == Decimal(total)
        assert quote.total_rupee_outlay == Decimal(debit)

    def test_cost_quote_fields_backward_compatible(self) -> None:
        """The original 13 fields in their original order; provider_id only appended."""
        assert [f.name for f in fields(CostQuote)] == [
            "provider_name", "invoice_amount", "invoice_currency", "mid_market_rate",
            "fx_markup_cost_inr", "fixed_fee_inr", "percentage_fee_inr",
            "intermediary_fee_inr", "tax_amount_inr", "total_fee_cost_inr",
            "total_additional_cost_inr", "total_rupee_outlay", "true_cost_percentage",
            "provider_id",
        ]
        assert [f.name for f in fields(ProviderConfig)][-1] == "provider_id"
        # Positional construction written before provider_id existed still works.
        old_style = ProviderConfig("P", Decimal("0"), Decimal("0"), Decimal("0"), Decimal("0"), "USD")
        assert old_style.provider_id is None
        quote = calculate_payment_cost(Invoice("X", Decimal("1"), "USD"), old_style, USD_INR, Decimal("0.18"))
        assert quote.provider_id is None and quote.provider_name == "P"


# ---------------------------------------------------------------------------
# E2. Provider identity on every quote, and provider lookup
# ---------------------------------------------------------------------------


class TestProviderIdentityOnQuotes:
    @pytest.mark.parametrize("currency", ENABLED)
    def test_configs_carry_canonical_id(self, currency: str) -> None:
        assert [(c.provider_id, c.provider_name) for c in configs(currency)] == [
            (pid, v[0]) for pid, v in CANONICAL.items()
        ]

    @pytest.mark.parametrize("currency", ENABLED)
    def test_every_quote_has_id_and_name(self, currency: str) -> None:
        quotes = compare(currency).quotes
        assert sorted((q.provider_id, q.provider_name) for q in quotes) == sorted(
            (pid, v[0]) for pid, v in CANONICAL.items()
        )
        assert all(isinstance(q.provider_id, str) and q.provider_id for q in quotes)

    @pytest.mark.parametrize("currency", ENABLED)
    def test_id_does_not_change_any_amount(self, currency: str) -> None:
        """Identity is carried, never priced: removing the id gives the same numbers."""
        with_id = compare(currency)
        without = compare_routes(
            Invoice(f"INV-{currency}", AMOUNTS[currency], currency),
            [replace(c, provider_id=None) for c in configs(currency)],
            RATES[currency],
            load_canonical_pricing().tax_rate,
        )
        assert [replace(q, provider_id=None) for q in with_id.quotes] == list(without.quotes)

    @pytest.mark.parametrize("bad", [5, b"BANK", ["BANK"]])
    def test_provider_id_must_be_text(self, bad: Any) -> None:
        with pytest.raises(ValueError, match="provider_id must be text"):
            ProviderConfig("P", Decimal("0"), Decimal("0"), Decimal("0"), Decimal("0"), "USD", bad)

    def test_lookup_each_provider_exactly(self) -> None:
        for pid, (name, m, f, p, i) in CANONICAL.items():
            provider = get_canonical_provider(pid)
            assert isinstance(provider, CanonicalProvider)
            assert (provider.provider_id, provider.provider_name) == (pid, name)
            assert (provider.fx_markup, provider.fixed_fee_usd, provider.percentage_fee,
                    provider.intermediary_fee_usd) == tuple(map(Decimal, (m, f, p, i)))

    @pytest.mark.parametrize("unknown", ["bank", "Bank wire", " BANK", "BANK ", "PROV_D", ""])
    def test_lookup_is_exact_never_normalised(self, unknown: str) -> None:
        with pytest.raises(ValueError, match="Unknown provider_id .*Known provider ids: BANK, PROV_A, PROV_B, PROV_C"):
            get_canonical_provider(unknown)

    def test_lookup_bad_arguments(self) -> None:
        with pytest.raises(ValueError, match="provider_id must be text"):
            get_canonical_provider(None)  # type: ignore[arg-type]
        with pytest.raises(ValueError, match="CanonicalPricing"):
            get_canonical_provider("BANK", pricing={"providers": []})  # type: ignore[arg-type]

    def test_lookup_uses_given_pricing(self, tmp_path: Path) -> None:
        data = canonical_json()
        data["providers"] = data["providers"][:1]
        pricing = load_canonical_pricing(write_json(tmp_path, data))
        assert get_canonical_provider("BANK", pricing).provider_name == "Bank wire"
        with pytest.raises(ValueError, match="Unknown provider_id 'PROV_A'"):
            get_canonical_provider("PROV_A", pricing)


# ---------------------------------------------------------------------------
# E3. Pricing enabled: supported is not the same as enabled
# ---------------------------------------------------------------------------


class TestPricingEnabled:
    def test_enabled_set(self) -> None:
        assert PRICING_ENABLED_CURRENCIES == ENABLED
        assert set(SUPPORTED_CURRENCIES) - set(PRICING_ENABLED_CURRENCIES) == set(DISABLED)

    def test_disabled_groups(self) -> None:
        """GBP/SGD await Data confirmation; AED/AUD/CAD await written approval."""
        assert PENDING_DATA_CONFIRMATION_CURRENCIES == ("GBP", "SGD")
        assert PENDING_WRITTEN_APPROVAL_CURRENCIES == ("AED", "AUD", "CAD")
        groups = (PRICING_ENABLED_CURRENCIES, PENDING_DATA_CONFIRMATION_CURRENCIES,
                  PENDING_WRITTEN_APPROVAL_CURRENCIES)
        assert sorted(c for g in groups for c in g) == sorted(SUPPORTED_CURRENCIES)

    def test_pricing_approval_statuses(self) -> None:
        expected = {"USD": PROJECT_SUPPORTED_UNCONFIRMED, "EUR": PROJECT_SUPPORTED_UNCONFIRMED,
                    "JPY": PROJECT_SUPPORTED_UNCONFIRMED, "GBP": PENDING_DATA_CONFIRMATION,
                    "SGD": PENDING_DATA_CONFIRMATION, "AED": PENDING_WRITTEN_APPROVAL,
                    "AUD": PENDING_WRITTEN_APPROVAL, "CAD": PENDING_WRITTEN_APPROVAL}
        assert {c: pricing_approval(c) for c in SUPPORTED_CURRENCIES} == expected
        for code in ("CNY", "INR", "usd", ""):
            assert pricing_approval(code) == UNSUPPORTED

    def test_no_status_means_approved(self) -> None:
        """No currency has explicit Data-team approval, so no value can say so."""
        values = {pricing_approval(c) for c in SUPPORTED_CURRENCIES + ("CNY",)}
        assert not any(v.startswith("approved") or "data_approved" in v for v in values)
        public = set(provider_configs_module.__all__)
        assert not public & {"DATA_APPROVED_CURRENCIES", "APPROVED_SYNTHETIC", "UNCONFIRMED_CURRENCIES",
                             "UNCONFIRMED", "NOT_APPROVED"}
        assert not hasattr(provider_configs_module, "APPROVED_SYNTHETIC")

    @pytest.mark.parametrize("currency", DISABLED)
    def test_disabled_currency_refused_with_explicit_error(self, currency: str) -> None:
        message = (
            f"{currency} provider pricing is not approved: converting the USD fixed and "
            f"intermediary fees into {currency} awaits written Data-team approval. "
            "No fees or quotes are produced."
        )
        with pytest.raises(ValueError) as error:
            get_provider_configs(currency, usd_inr_rate=USD_INR, invoice_inr_rate=RATES[currency])
        assert str(error.value) == message

    @pytest.mark.parametrize("currency", DISABLED)
    def test_refused_before_any_rate_check(self, currency: str) -> None:
        """No rate, a bad rate or a good rate: the answer is the same."""
        for kwargs in ({}, {"invoice_inr_rate": Decimal("0")}, {"invoice_inr_rate": RATES[currency]}):
            with pytest.raises(ValueError, match="pricing is not approved"):
                get_provider_configs(currency, usd_inr_rate=USD_INR, **kwargs)
        with pytest.raises(ValueError, match="pricing is not approved"):
            get_provider_configs(currency, usd_inr_rate=None, invoice_inr_rate=RATES[currency])  # type: ignore[arg-type]

    @pytest.mark.parametrize("currency", DISABLED)
    def test_formula_itself_still_supported(self, currency: str) -> None:
        """Only the approval is missing: the conversion is exact for these currencies too."""
        rate = RATES[currency]
        assert close_to(convert_usd_fee(Decimal("15"), USD_INR, rate), Fraction(15) * Fraction(USD_INR) / Fraction(rate))
        assert close_to(convert_usd_fee(Decimal("20"), USD_INR, rate), Fraction(20) * Fraction(USD_INR) / Fraction(rate))

    def test_unsupported_still_reported_as_unsupported(self) -> None:
        with pytest.raises(ValueError, match="Unsupported currency 'CNY'"):
            get_provider_configs("CNY", usd_inr_rate=USD_INR, invoice_inr_rate=Decimal("11.5"))


# ---------------------------------------------------------------------------
# F. One pricing source, and the documented example
# ---------------------------------------------------------------------------


class TestProviderNaming:
    def test_bank_wire_exact_spelling_everywhere(self) -> None:
        raw = json.loads(CANONICAL_PATH.read_text(encoding="utf-8"))
        assert [p["name"] for p in raw["providers"]] == ["Bank wire", "Provider A", "Provider B", "Provider C"]
        assert [p.provider_name for p in load_canonical_pricing().providers] == list(NAMES)
        for currency in CURRENCIES:
            assert [c.provider_name for c in configs(currency)] == list(NAMES)
            assert {q.provider_name for q in compare(currency).quotes} == set(NAMES)
        assert compare("JPY").most_expensive_provider == "Bank wire"

    def test_no_other_spelling_in_repository(self) -> None:
        pattern = re.compile(r"bank[ _-]?wire", re.I)
        bad = []
        for path in REPO_ROOT.rglob("*"):
            if ".git" in path.parts or path.suffix not in {".py", ".md", ".json", ".csv"}:
                continue
            for match in pattern.findall(path.read_text(encoding="utf-8")):
                if match not in ("Bank wire", "bank_wire"):  # bank_wire: test function names
                    bad.append(f"{path.relative_to(REPO_ROOT)}: {match}")
        assert bad == []

    def test_each_provider_listed_once(self) -> None:
        pricing = load_canonical_pricing()
        assert len({p.provider_id for p in pricing.providers}) == len(pricing.providers) == 4
        assert len({p.provider_name.casefold() for p in pricing.providers}) == 4


class TestSinglePricingSource:
    def test_canonical_file_matches_data_team_source(self) -> None:
        """Fails if providers.json drifts from the verified Data team copy.

        If the Data team changes the file, re-verify it and update the hash
        and the expected values on purpose.
        """
        assert hashlib.sha256(CANONICAL_PATH.read_bytes()).hexdigest() == DATA_TEAM_SOURCE_SHA256

    def test_only_one_providers_json_in_repository(self) -> None:
        found = [
            p for p in REPO_ROOT.rglob("providers.json")
            if ".git" not in p.parts and "node_modules" not in p.parts
        ]
        assert found == [CANONICAL_PATH]

    def test_no_fee_values_in_backend_code(self) -> None:
        """No backend module may hold its own copy of provider prices."""
        number = re.compile(r"-?\d+(\.\d+)?")
        for module in sorted((REPO_ROOT / "backend").glob("*.py")):
            tree = ast.parse(module.read_text(encoding="utf-8"))
            texts = [n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)]
            assert not {"PROV_A", "PROV_B", "PROV_C", "Bank wire"} & set(texts), module.name
            if module.name == "provider_configs.py":
                numeric_texts = {t for t in texts if number.fullmatch(t)}
                assert numeric_texts <= {"1", "0"}, numeric_texts
