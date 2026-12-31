"""Tests for the Backend C integration layer: quote_invoice_routes.

Run from the repository root:

    python -m pytest tests/test_route_quotes.py -v

Expected costs are typed in here (worked out separately with exact
fractions; see tests/test_provider_configs.py). Rates are illustrative test
fixtures, INR per 1 unit, not live rates. Provider fees come only from the
canonical providers.json.
"""

from __future__ import annotations

import ast
import csv
import hashlib
import json
import os
import re
from collections import Counter
from dataclasses import FrozenInstanceError, fields
from decimal import ROUND_HALF_UP, Decimal
from fractions import Fraction
from pathlib import Path
from typing import Any

import pytest

from backend.cost_engine import calculate_payment_cost, compare_routes
from backend.cost_models import CostQuote, Invoice, ProviderConfig
from backend.provider_configs import (
    PRICING_ENABLED_CURRENCIES,
    SUPPORTED_CURRENCIES,
    convert_usd_fee,
    get_provider_configs,
    load_canonical_pricing,
)
from backend.route_quotes import (
    AVAILABLE,
    INVALID_RATE,
    MISSING_RATE,
    PRICING_NOT_APPROVED,
    UNAVAILABLE,
    UNSUPPORTED_CURRENCY,
    ProviderQuote,
    RouteQuotes,
    available_currencies,
    quote_invoice_routes,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
#: The official Data package pinned with the Data team
#: (docs/backend_c_integration.md, section 2). Backend A and Backend C must use this identical archive.
OFFICIAL_PACKAGE_NAME = "CrossBorderIQ_Updated_2026-12-29_Updated.zip"
OFFICIAL_PACKAGE_SHA256 = "ea3452d573e826e4c0fc4fb4793627ddf0de3355b6a6e7e0d90482067cb98922"
#: CROSSBORDER_DATA_ZIP: path to that archive. CROSSBORDER_DATA_DIR: the
#: extracted folder that directly contains 07_synthetic_demo_data/. Without
#: CROSSBORDER_DATA_DIR, a crossborder-iq-data/ folder in the repository is
#: used if present (for example after merging the upload branch).
PACKAGE_ZIP = os.environ.get("CROSSBORDER_DATA_ZIP")
DATA_ROOT = (
    Path(os.environ["CROSSBORDER_DATA_DIR"]).expanduser()
    if os.environ.get("CROSSBORDER_DATA_DIR")
    else REPO_ROOT / "crossborder-iq-data"
)

#: Illustrative rates, INR per 1 unit (JPY per 1 yen). Test fixtures only.
RATES = {
    "USD": Decimal("83"), "EUR": Decimal("90"), "GBP": Decimal("105"), "SGD": Decimal("62"),
    "JPY": Decimal("0.55"), "AED": Decimal("22.6"), "AUD": Decimal("54"), "CAD": Decimal("61"),
}
AMOUNTS = {c: Decimal("1000") for c in RATES} | {"JPY": Decimal("150000")}
#: Currencies whose provider pricing is produced (a project decision; no
#: currency has explicit Data-team pricing approval), and those disabled
#: until explicit written Data-team confirmation.
ENABLED = ("USD", "EUR", "JPY")
DISABLED = ("GBP", "SGD", "AED", "AUD", "CAD")
#: Canonical identity, typed in from providers.json.
IDS = {"Bank wire": "BANK", "Provider A": "PROV_A", "Provider B": "PROV_B", "Provider C": "PROV_C"}
#: Expected ranking (provider_id, total additional cost INR), cheapest first.
EXPECTED_RANKING = {
    "USD": [("PROV_B", "1162.00"), ("PROV_A", "1379.46"), ("PROV_C", "4445.48"), ("BANK", "5019.84")],
    "EUR": [("PROV_B", "1260.00"), ("PROV_A", "1454.50"), ("PROV_C", "4490.00"), ("BANK", "5154.10")],
    "JPY": [("PROV_B", "1155.00"), ("PROV_A", "1374.10"), ("PROV_C", "4442.30"), ("BANK", "5010.25")],
}


#: The current integration snapshot, 12_live_data/fx_latest.json (as_of
#: 2026-12-28, status "live"), typed in: INR per 1 unit. It has neither EUR
#: nor AED. Its CNY, CHF, HKD, THB, MYR and KRW rates are left out: those
#: currencies are not supported.
DATA_TEAM_FX_LATEST = {
    "USD": Decimal("93.4958321626"), "GBP": Decimal("119.4971150854"),
    "SGD": Decimal("71.8582637489"), "JPY": Decimal("0.5750979376"),
    "AUD": Decimal("60.7802605943"), "CAD": Decimal("65.1559950395"),
}
#: Quotable with that snapshot: EUR has no rate; GBP, SGD, AED, AUD, CAD
#: have pricing disabled.
CURRENT_AVAILABLE = ("USD", "JPY")


def not_approved_message(currency: str) -> str:
    return (
        f"{currency} provider pricing is not approved: converting the USD fixed and "
        f"intermediary fees into {currency} awaits written Data-team approval. "
        "No fees or quotes are produced."
    )


def invoice(currency: str, amount: Decimal | None = None) -> Invoice:
    return Invoice(f"INV-{currency}", AMOUNTS.get(currency, Decimal("1000")) if amount is None else amount, currency)


def quote(currency: str, rates: dict[str, Any] | None = None) -> RouteQuotes:
    return quote_invoice_routes(invoice(currency), RATES if rates is None else rates)


# ---------------------------------------------------------------------------
# Available quotes: all eight currencies
# ---------------------------------------------------------------------------


class TestAvailableQuotes:
    def test_eight_supported_three_enabled(self) -> None:
        assert SUPPORTED_CURRENCIES == ("USD", "EUR", "GBP", "SGD", "JPY", "AED", "AUD", "CAD")
        assert PRICING_ENABLED_CURRENCIES == ENABLED
        assert set(EXPECTED_RANKING) == set(ENABLED)

    @pytest.mark.parametrize("currency", ENABLED)
    def test_ranked_quotes_with_ids(self, currency: str) -> None:
        result = quote(currency)
        assert result.status == AVAILABLE
        assert result.unavailable_reason is None and result.message is None
        assert result.invoice_id == f"INV-{currency}" and result.invoice_currency == currency
        assert [(q.provider_id, str(q.quote.total_additional_cost_inr)) for q in result.quotes] == (
            EXPECTED_RANKING[currency]
        )
        assert result.cheapest_provider_id == EXPECTED_RANKING[currency][0][0]
        assert result.most_expensive_provider_id == EXPECTED_RANKING[currency][-1][0]

    @pytest.mark.parametrize("currency", ENABLED)
    def test_id_and_name_from_canonical_file(self, currency: str) -> None:
        for item in quote(currency).quotes:
            assert isinstance(item, ProviderQuote)
            assert IDS[item.provider_name] == item.provider_id
            assert item.provider_name == item.quote.provider_name

    @pytest.mark.parametrize("currency", ENABLED)
    def test_every_cost_quote_carries_id_and_name(self, currency: str) -> None:
        quotes = [item.quote for item in quote(currency).quotes]
        assert len(quotes) == 4
        assert sorted((q.provider_id, q.provider_name) for q in quotes) == sorted(
            (pid, name) for name, pid in IDS.items()
        )
        assert all(item.quote.provider_id == item.provider_id for item in quote(currency).quotes)

    @pytest.mark.parametrize("currency", ENABLED)
    def test_same_quotes_as_engine(self, currency: str) -> None:
        """The layer only adds ids: quotes equal the engine's own result."""
        pricing = load_canonical_pricing()
        configs = get_provider_configs(
            currency, usd_inr_rate=RATES["USD"], invoice_inr_rate=RATES[currency], pricing=pricing
        )
        engine = compare_routes(invoice(currency), configs, RATES[currency], pricing.tax_rate)
        assert tuple(q.quote for q in quote(currency).quotes) == engine.quotes

    def test_bank_wire_jpy_example(self) -> None:
        bank = next(q for q in quote("JPY").quotes if q.provider_id == "BANK")
        assert bank.provider_name == "Bank wire"
        assert bank.quote.fixed_fee_inr == Decimal("1245.00")  # ¥2,263.6363… × 0.55
        assert bank.quote.total_rupee_outlay == Decimal("87510.25")

    def test_usd_needs_only_usd_rate(self) -> None:
        assert quote("USD", {"USD": Decimal("83")}).status == AVAILABLE

    def test_other_rates_ignored(self) -> None:
        assert quote("JPY", RATES | {"XYZ": "nonsense"}) == quote("JPY")

    @pytest.mark.parametrize("currency", ["JPY", "GBP"])
    def test_deterministic(self, currency: str) -> None:
        assert quote(currency) == quote(currency)
        assert quote(currency).to_dict() == quote(currency).to_dict()

    def test_usd_baseline_needs_no_conversion(self) -> None:
        bank = next(q.quote for q in quote("USD").quotes if q.provider_id == "BANK")
        assert (bank.fixed_fee_inr, bank.intermediary_fee_inr) == (Decimal("1245.00"), Decimal("1660.00"))  # 15×83, 20×83

    def test_percentage_fee_and_markup_never_converted(self) -> None:
        """Only fixed and intermediary fees change with the invoice currency."""
        bank = next(q.quote for q in quote("EUR").quotes if q.provider_id == "BANK")
        assert bank.fx_markup_cost_inr == Decimal("1620.00")  # 1,000 × 90 × 0.018, markup as written
        assert bank.percentage_fee_inr == Decimal("90.00")  # 0.001 × 1,000 × 90, percentage as written
        assert bank.fixed_fee_inr == Decimal("1245.00")  # (15 × 83/90) × 90

    def test_result_is_immutable(self) -> None:
        with pytest.raises(FrozenInstanceError):
            quote("USD").status = UNAVAILABLE  # type: ignore[misc]


# ---------------------------------------------------------------------------
# Unavailable quotes: never a substituted rate or price
# ---------------------------------------------------------------------------


class TestUnavailable:
    @pytest.mark.parametrize("currency", ["CNY", "CHF", "HKD", "XYZ"])
    def test_unsupported_currency(self, currency: str) -> None:
        result = quote(currency, RATES | {currency: Decimal("10")})
        assert result.status == UNAVAILABLE
        assert result.unavailable_reason == UNSUPPORTED_CURRENCY
        assert result.message is not None and f"Unsupported currency '{currency}'" in result.message
        assert result.quotes == () and result.cheapest_provider_id is None

    @pytest.mark.parametrize("currency", ENABLED)
    def test_missing_usd_rate(self, currency: str) -> None:
        rates = {k: v for k, v in RATES.items() if k != "USD"}
        result = quote(currency, rates)
        assert (result.status, result.unavailable_reason) == (UNAVAILABLE, MISSING_RATE)
        assert result.message is not None and result.message.startswith("USD/INR rate is missing")

    @pytest.mark.parametrize("currency", ENABLED[1:])
    def test_missing_invoice_rate(self, currency: str) -> None:
        result = quote(currency, {"USD": Decimal("83")})
        assert (result.status, result.unavailable_reason) == (UNAVAILABLE, MISSING_RATE)
        assert result.message is not None and result.message.startswith(f"{currency}/INR rate is missing")

    def test_none_counts_as_missing(self) -> None:
        assert quote("JPY", RATES | {"JPY": None}).unavailable_reason == MISSING_RATE

    @pytest.mark.parametrize(
        "bad", [Decimal("0"), Decimal("-1"), Decimal("-0"), Decimal("NaN"), Decimal("sNaN"),
                Decimal("Infinity"), 22.6, 22, "22.6", True],
    )
    @pytest.mark.parametrize("which", ["USD", "JPY"])
    def test_invalid_rate(self, bad: Any, which: str) -> None:
        result = quote("JPY", RATES | {which: bad})
        assert (result.status, result.unavailable_reason) == (UNAVAILABLE, INVALID_RATE)
        assert result.message is not None and result.message.startswith(f"{which}/INR rate must be")

    def test_jpy_rate_per_unit_is_documented_not_guessed(self) -> None:
        """A per-100-yen rate is a valid number, so it is priced as given:
        fees in yen come out 100 times smaller. Callers must pass per-1-yen."""
        per_unit = next(q for q in quote("JPY").quotes if q.provider_id == "BANK")
        per_100 = next(q for q in quote("JPY", RATES | {"JPY": Decimal("55")}).quotes if q.provider_id == "BANK")
        assert per_unit.quote.fixed_fee_inr == per_100.quote.fixed_fee_inr == Decimal("1245.00")
        assert per_100.quote.invoice_amount * per_100.quote.mid_market_rate == Decimal("8250000")  # 100× too much

    def test_to_dict_when_unavailable(self) -> None:
        data = quote("EUR", {"USD": Decimal("83")}).to_dict()
        assert data["status"] == "unavailable" and data["unavailable_reason"] == "missing_rate"
        assert data["quotes"] == [] and data["cheapest_provider_id"] is None
        json.dumps(data)


class TestPricingNotApproved:
    """GBP, SGD, AED, AUD, CAD: supported by the conversion, pricing disabled until Data confirms."""

    @pytest.mark.parametrize(
        "rates",
        [RATES, {"USD": Decimal("83")}, {}, RATES | {"USD": Decimal("0")}, RATES | {c: "x" for c in DISABLED}],
        ids=["all-rates", "usd-only", "no-rates", "bad-usd", "bad-invoice-rate"],
    )
    @pytest.mark.parametrize("currency", DISABLED)
    def test_unavailable_whatever_the_rates(self, currency: str, rates: dict[str, Any]) -> None:
        result = quote(currency, rates)
        assert (result.status, result.unavailable_reason) == (UNAVAILABLE, PRICING_NOT_APPROVED)
        assert result.message == not_approved_message(currency)
        assert result.quotes == ()
        assert result.cheapest_provider_id is None and result.most_expensive_provider_id is None

    @pytest.mark.parametrize("currency", DISABLED)
    def test_never_listed_as_available(self, currency: str) -> None:
        assert currency in SUPPORTED_CURRENCIES
        assert currency not in available_currencies(RATES)
        assert currency not in available_currencies(DATA_TEAM_FX_LATEST)

    @pytest.mark.parametrize("currency", ["GBP", "AUD"])
    def test_to_dict(self, currency: str) -> None:
        data = quote(currency).to_dict()
        assert (data["status"], data["unavailable_reason"]) == ("unavailable", "pricing_not_approved")
        assert data["quotes"] == [] and data["message"] == not_approved_message(currency)
        json.dumps(data)

    def test_unsupported_reported_before_approval(self) -> None:
        assert quote("CNY", RATES | {"CNY": Decimal("11.5")}).unavailable_reason == UNSUPPORTED_CURRENCY


class TestBadRequests:
    @pytest.mark.parametrize(
        "bad_invoice",
        [
            Invoice("", Decimal("10"), "USD"),
            Invoice("X", Decimal("0"), "USD"),
            Invoice("X", Decimal("-5"), "EUR"),
            Invoice("X", Decimal("10"), "usd"),
            Invoice("X", Decimal("10"), "INR"),
        ],
    )
    def test_invalid_invoice_raises(self, bad_invoice: Invoice) -> None:
        with pytest.raises(ValueError):
            quote_invoice_routes(bad_invoice, RATES)

    def test_not_an_invoice(self) -> None:
        with pytest.raises(ValueError):
            quote_invoice_routes({"invoice_id": "X"}, RATES)  # type: ignore[arg-type]

    @pytest.mark.parametrize("rates", [None, [("USD", Decimal("83"))], "USD=83"])
    def test_rates_must_be_mapping(self, rates: Any) -> None:
        with pytest.raises(ValueError, match="inr_rates must be a mapping"):
            quote_invoice_routes(invoice("USD"), rates)

    def test_pricing_must_be_canonical(self) -> None:
        with pytest.raises(ValueError, match="CanonicalPricing"):
            quote_invoice_routes(invoice("USD"), RATES, pricing="providers.json")  # type: ignore[arg-type]

    def test_bad_pricing_file_raises(self, tmp_path: Path) -> None:
        with pytest.raises(ValueError, match="not found"):
            quote_invoice_routes(invoice("USD"), RATES, pricing=load_canonical_pricing(tmp_path / "x.json"))


# ---------------------------------------------------------------------------
# API contract for Backend C
# ---------------------------------------------------------------------------


class TestApiContract:
    def test_to_dict_shape(self) -> None:
        data = quote("EUR").to_dict()
        json.dumps(data)
        assert list(data) == [
            "invoice_id", "invoice_currency", "status", "pricing_approval", "unavailable_reason",
            "message", "cheapest_provider_id", "most_expensive_provider_id", "quotes",
        ]
        assert data["pricing_approval"] == "project_supported_unconfirmed"
        first = data["quotes"][0]
        assert list(first)[:2] == ["provider_id", "provider_name"]
        assert list(first)[1:] == [f.name for f in fields(CostQuote) if f.name != "provider_id"]
        # Same keys, in the same order, as before CostQuote gained provider_id.
        assert list(first) == [
            "provider_id", "provider_name", "invoice_amount", "invoice_currency", "mid_market_rate",
            "fx_markup_cost_inr", "fixed_fee_inr", "percentage_fee_inr", "intermediary_fee_inr",
            "tax_amount_inr", "total_fee_cost_inr", "total_additional_cost_inr", "total_rupee_outlay",
            "true_cost_percentage",
        ]
        assert first["provider_id"] == "PROV_B" and first["provider_name"] == "Provider B"
        assert first["total_additional_cost_inr"] == "1260.00"  # Decimal as exact text
        assert data["most_expensive_provider_id"] == "BANK"

    @pytest.mark.parametrize("currency, status", [
        ("USD", "project_supported_unconfirmed"), ("JPY", "project_supported_unconfirmed"),
        ("EUR", "project_supported_unconfirmed"), ("GBP", "pending_data_confirmation"),
        ("SGD", "pending_data_confirmation"), ("AED", "pending_written_approval"),
        ("AUD", "pending_written_approval"), ("CAD", "pending_written_approval"),
        ("CNY", "unsupported"),
    ])
    def test_every_result_carries_pricing_status(self, currency: str, status: str) -> None:
        """Direct library callers see the status too; an available quote is never 'approved'."""
        rates = RATES | {"CNY": Decimal("11")}
        for given in (rates, {}):
            result = quote_invoice_routes(Invoice("INV-PA", Decimal("1000"), currency), given)
            assert result.pricing_approval == status
            assert result.to_dict()["pricing_approval"] == status

    def test_every_provider_once(self) -> None:
        for currency in ENABLED:
            data = quote(currency).to_dict()
            assert sorted(q["provider_id"] for q in data["quotes"]) == sorted(IDS.values())  # type: ignore[union-attr]

    def test_backend_c_doc_example_runs(self) -> None:
        doc = (REPO_ROOT / "docs" / "backend_c_integration.md").read_text(encoding="utf-8")
        section = doc[doc.index("## 9. Integration example"):]
        code = re.search(r"```python\n(.*?)```", section, re.S)
        assert code is not None
        namespace: dict[str, Any] = {}
        exec(compile(code.group(1), "docs/backend_c_integration.md", "exec"), namespace)
        compare = namespace["cost_comparison"]
        eur = compare({"invoice_id": "INV-9", "amount": "1000", "currency": "EUR"}, {"USD": "83", "EUR": "90"})
        json.dumps(eur)
        assert eur["status"] == "available" and eur["cheapest_provider_id"] == "PROV_B"
        assert eur["quotes"][-1]["provider_name"] == "Bank wire"
        jpy = compare({"invoice_id": "INV-10", "amount": "150000", "currency": "JPY"}, {"USD": "83", "JPY": "0.55"})
        assert jpy["quotes"][-1]["total_additional_cost_inr"] == "5010.25"
        aed = compare({"invoice_id": "INV-11", "amount": "1000", "currency": "AED"}, {"USD": "83", "AED": "22.6"})
        assert aed["status"] == "unavailable" and aed["unavailable_reason"] == "pricing_not_approved"
        gbp = compare({"invoice_id": "INV-14", "amount": "1000", "currency": "GBP"}, {"USD": "83", "GBP": "105"})
        assert gbp["status"] == "unavailable" and gbp["unavailable_reason"] == "pricing_not_approved"
        eur = compare({"invoice_id": "INV-13", "amount": "1000", "currency": "EUR"}, {"USD": "83"})
        assert eur["status"] == "unavailable" and eur["unavailable_reason"] == "missing_rate"
        cny = compare({"invoice_id": "INV-12", "amount": "1", "currency": "CNY"}, {"USD": "83", "CNY": "11.5"})
        assert cny["unavailable_reason"] == "unsupported_currency"
        with pytest.raises(ValueError, match="decimal text"):
            compare({"invoice_id": "X", "amount": "1", "currency": "EUR"}, {"USD": "eighty-three"})
        with pytest.raises(ValueError):
            compare({"invoice_id": "X", "amount": "-1", "currency": "EUR"}, {"USD": "83", "EUR": "90"})


# ---------------------------------------------------------------------------
# Which currencies can be quoted, and the documented responses
# ---------------------------------------------------------------------------


def no_floats(value: object) -> bool:
    if isinstance(value, float):
        return False
    if isinstance(value, dict):
        return all(no_floats(v) for v in value.values())
    if isinstance(value, list):
        return all(no_floats(v) for v in value)
    return True


class TestAvailability:
    def test_current_snapshot_has_four_available(self) -> None:
        assert available_currencies(DATA_TEAM_FX_LATEST) == CURRENT_AVAILABLE

    def test_current_snapshot_unavailable_set(self) -> None:
        unavailable = set(SUPPORTED_CURRENCIES) - set(available_currencies(DATA_TEAM_FX_LATEST))
        assert unavailable == {"EUR", "GBP", "SGD", "AED", "AUD", "CAD"}
        reasons = {
            c: quote_invoice_routes(Invoice(f"INV-{c}", Decimal("2500"), c), DATA_TEAM_FX_LATEST).unavailable_reason
            for c in sorted(unavailable)
        }
        assert reasons == {c: PRICING_NOT_APPROVED for c in DISABLED} | {"EUR": MISSING_RATE}

    def test_eur_unavailable_without_approved_rate(self) -> None:
        """Regression: no EUR rate in the snapshot means no quote, never a guessed or cached rate."""
        result = quote_invoice_routes(Invoice("INV-EUR", Decimal("2500"), "EUR"), DATA_TEAM_FX_LATEST)
        assert (result.status, result.unavailable_reason) == (UNAVAILABLE, MISSING_RATE)
        assert result.message == "EUR/INR rate is missing (INR per 1 EUR); no rate is assumed."
        assert result.quotes == () and result.cheapest_provider_id is None and result.most_expensive_provider_id is None

    def test_eur_quotable_once_rate_explicitly_supplied(self) -> None:
        """EUR pricing exists; only the rate is missing. The caller decides which rate is approved."""
        rates = DATA_TEAM_FX_LATEST | {"EUR": Decimal("90")}
        assert "EUR" in available_currencies(rates)
        result = quote_invoice_routes(Invoice("X", Decimal("1000"), "EUR"), rates)
        assert result.status == AVAILABLE and len(result.quotes) == 4
        assert all(q.quote.mid_market_rate == Decimal("90") for q in result.quotes)

    @pytest.mark.parametrize(
        ("currency", "rate"),
        [("GBP", "119.4971150854"), ("SGD", "71.8582637489"), ("AED", "22.6"),
         ("AUD", "60.7802605943"), ("CAD", "65.1559950395")],
    )
    def test_disabled_pricing_not_quotable_even_with_rate(self, currency: str, rate: str) -> None:
        rates = DATA_TEAM_FX_LATEST | {currency: Decimal(rate)}
        assert currency not in available_currencies(rates)
        result = quote_invoice_routes(Invoice("X", Decimal("1000"), currency), rates)
        assert (result.status, result.unavailable_reason) == (UNAVAILABLE, PRICING_NOT_APPROVED)

    @pytest.mark.parametrize("bad", [Decimal("0"), Decimal("-90"), Decimal("NaN"), 90.0, "90"])
    @pytest.mark.parametrize("currency", ["EUR", "JPY"])
    def test_invalid_supplied_rate_still_unavailable(self, currency: str, bad: Any) -> None:
        rates = DATA_TEAM_FX_LATEST | {currency: bad}
        assert currency not in available_currencies(rates)
        assert quote_invoice_routes(Invoice("X", Decimal("1000"), currency), rates).unavailable_reason == INVALID_RATE

    def test_fee_conversion_with_current_snapshot(self) -> None:
        """USD 15 / USD 20 Bank wire fees, converted to JPY, still cost USD 15 / USD 20 in INR."""
        bank = next(q for q in quote_invoice_routes(
            Invoice("X", Decimal("150000"), "JPY"), DATA_TEAM_FX_LATEST).quotes if q.provider_id == "BANK")
        usd = Decimal("93.4958321626")
        assert bank.provider_name == "Bank wire"
        assert bank.quote.fixed_fee_inr == (15 * usd).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        assert bank.quote.intermediary_fee_inr == (20 * usd).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    def test_all_rates_give_only_enabled_currencies(self) -> None:
        assert available_currencies(RATES) == ENABLED

    @pytest.mark.parametrize("usd", [None, Decimal("0"), Decimal("NaN"), 83.0])
    def test_nothing_available_without_valid_usd_rate(self, usd: Any) -> None:
        assert available_currencies(RATES | {"USD": usd}) == ()

    def test_invalid_rate_excludes_currency(self) -> None:
        assert "EUR" not in available_currencies(RATES | {"EUR": Decimal("-90")})
        assert "JPY" not in available_currencies(RATES | {"JPY": "0.55"})

    def test_unsupported_codes_never_listed(self) -> None:
        assert available_currencies(RATES | {"CNY": Decimal("11.5")}) == ENABLED

    def test_rates_must_be_mapping(self) -> None:
        with pytest.raises(ValueError, match="inr_rates must be a mapping"):
            available_currencies([("USD", Decimal("83"))])  # type: ignore[arg-type]

    def test_consistent_with_quotes(self) -> None:
        for rates in (RATES, DATA_TEAM_FX_LATEST, {"USD": Decimal("83")}, {}):
            for currency in SUPPORTED_CURRENCIES:
                expected = currency in available_currencies(rates)
                assert (quote(currency, rates).status == AVAILABLE) is expected, (currency, rates)


class TestDocumentedResponses:
    def json_blocks(self) -> list[Any]:
        doc = (REPO_ROOT / "docs" / "backend_c_integration.md").read_text(encoding="utf-8")
        section = doc[doc.index("## 7. Example responses"):doc.index("## 8. Errors")]
        return [json.loads(block) for block in re.findall(r"```json\n(.*?)```", section, re.S)]

    def test_doc_examples_are_real_output(self) -> None:
        jpy, gbp, eur = self.json_blocks()
        rates = {"USD": DATA_TEAM_FX_LATEST["USD"], "JPY": DATA_TEAM_FX_LATEST["JPY"]}
        assert jpy == quote_invoice_routes(Invoice("INV-2041", Decimal("400000"), "JPY"), rates).to_dict()
        for example, currency, invoice_id in ((gbp, "GBP", "INV-2042"), (eur, "EUR", "INV-2043")):
            assert example == quote_invoice_routes(
                Invoice(invoice_id, Decimal("2500"), currency), DATA_TEAM_FX_LATEST
            ).to_dict()
        assert sorted((q["provider_id"], q["provider_name"]) for q in jpy["quotes"]) == sorted(
            (pid, name) for name, pid in IDS.items()
        )
        assert (gbp["unavailable_reason"], eur["unavailable_reason"]) == ("pricing_not_approved", "missing_rate")

    def test_doc_jpy_totals_by_data_team_formula(self) -> None:
        """Cost = A·r·m + (1+t)·(r_usd·(F+I) + r·p·A), exact fractions, typed-in fees."""
        jpy, _, _ = self.json_blocks()
        A, r, ru, t = Fraction(400000), Fraction("0.5750979376"), Fraction("93.4958321626"), Fraction("0.18")
        fees = {"BANK": ("0.018", "15", "0.001", "20"), "PROV_A": ("0.006", "5", "0.004", "0"),
                "PROV_B": ("0.014", "0", "0", "0"), "PROV_C": ("0.004", "30", "0.002", "10")}
        for q in jpy["quotes"]:
            m, f, p, i = map(Fraction, fees[q["provider_id"]])
            cost = A * r * m + (1 + t) * (ru * (f + i) + r * p * A)
            expected = (Decimal(cost.numerator) / Decimal(cost.denominator)).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP)
            assert q["total_additional_cost_inr"] == str(expected), q["provider_id"]

    @pytest.mark.parametrize("currency", SUPPORTED_CURRENCIES)
    def test_json_has_no_floats_and_is_deterministic(self, currency: str) -> None:
        first = quote(currency).to_dict()
        assert no_floats(first)
        assert json.dumps(first) == json.dumps(quote(currency).to_dict())
        assert json.loads(json.dumps(first)) == first  # round-trips exactly


# ---------------------------------------------------------------------------
# Data team datasets (present once their branch is merged)
# ---------------------------------------------------------------------------

P3_INVOICES = DATA_ROOT / "10_priority3_synthetic_data" / "priority3_invoices.csv"
DEMO_INVOICES = DATA_ROOT / "07_synthetic_demo_data" / "invoices.csv"
DEMO_PAYMENTS = DATA_ROOT / "07_synthetic_demo_data" / "payments.csv"
FX_LATEST = DATA_ROOT / "12_live_data" / "fx_latest.json"
DATASETS_PRESENT = all(p.is_file() for p in (P3_INVOICES, DEMO_INVOICES, DEMO_PAYMENTS, FX_LATEST))
needs_datasets = pytest.mark.skipif(
    not DATASETS_PRESENT,
    reason=(
        f"Data files not found under {DATA_ROOT}: set CROSSBORDER_DATA_DIR to the extracted, "
        f"checksum-verified {OFFICIAL_PACKAGE_NAME}"
    ),
)


class TestNoSilentSubstitution:
    """Rates only ever come from the caller: no file, cache, fallback or literal."""

    #: Backend A's calculation modules. fx_snapshot.py is checked separately
    #: (reading the canonical snapshot is its job); Backend B's risk_*.py
    #: files are not Backend A's.
    BACKEND_FILES = [
        REPO_ROOT / "backend" / name
        for name in ("cost_engine.py", "cost_models.py", "provider_configs.py", "route_quotes.py",
                     "arrival_estimator.py", "arrival_calendar.py", "arrival_history.py", "arrival_models.py")
    ]

    @staticmethod
    def code_strings_and_imports(path: Path) -> list[str]:
        """String values and imported module names in the code, docstrings excluded."""
        tree = ast.parse(path.read_text(encoding="utf-8"))
        docstrings = {
            id(node.body[0].value)
            for node in ast.walk(tree)
            if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
            and node.body and isinstance(node.body[0], ast.Expr) and isinstance(node.body[0].value, ast.Constant)
        }
        found: list[str] = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docstrings:
                found.append(node.value)
            elif isinstance(node, ast.Import):
                found.extend(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                found.append(node.module)
        return found

    @pytest.mark.parametrize(
        "forbidden",
        ["fx_latest", "fx_last_good", "latest_rates_cache", "latest_rates_fallback", "reference_snapshot",
         "ecb_official_snapshot", "fx_inr_per_unit_daily", "99.3505", "99.345469", "urllib", "requests",
         "http", "socket"],
    )
    def test_backend_code_reads_no_rate_source(self, forbidden: str) -> None:
        assert self.BACKEND_FILES
        for path in self.BACKEND_FILES:
            assert not any(forbidden in text for text in self.code_strings_and_imports(path)), (path.name, forbidden)

    def test_snapshot_reader_uses_only_the_canonical_file(self) -> None:
        texts = self.code_strings_and_imports(REPO_ROOT / "backend" / "fx_snapshot.py")
        assert any("fx_latest.json" == t for t in texts)
        for other in ("fx_last_good", "latest_rates_cache", "latest_rates_fallback", "reference_snapshot",
                      "ecb_official_snapshot", "fx_inr_per_unit_daily", "99.3505", "99.345469",
                      "urllib", "requests", "http", "socket"):
            assert not any(other in t for t in texts), other

    def test_no_decimal_rate_literals_in_backend(self) -> None:
        """No FX rate is hard-coded: the only Decimal literals are small engine constants."""
        for path in self.BACKEND_FILES:
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "Decimal" and node.args:
                    arg = node.args[0]
                    if isinstance(arg, ast.Constant):
                        assert arg.value in ("1", "100", "0.01", "0.0001", "0", "INR"), (path.name, arg.value)

    def test_missing_eur_is_not_filled(self) -> None:
        result = quote_invoice_routes(Invoice("X", Decimal("1"), "EUR"), DATA_TEAM_FX_LATEST)
        assert result.unavailable_reason == MISSING_RATE and result.quotes == ()


class TestOfficialDataPackage:
    @pytest.mark.skipif(not PACKAGE_ZIP, reason=f"CROSSBORDER_DATA_ZIP not set (path to {OFFICIAL_PACKAGE_NAME})")
    def test_archive_matches_official_pin(self) -> None:
        archive = Path(str(PACKAGE_ZIP)).expanduser()
        assert archive.name == OFFICIAL_PACKAGE_NAME, "never substitute another archive"
        digest = hashlib.sha256()
        with archive.open("rb") as handle:
            for block in iter(lambda: handle.read(1 << 20), b""):
                digest.update(block)
        assert digest.hexdigest() == OFFICIAL_PACKAGE_SHA256

    @needs_datasets
    def test_package_providers_json_is_this_repository_copy(self) -> None:
        packaged = DATA_ROOT / "07_synthetic_demo_data" / "providers.json"
        repo_copy = REPO_ROOT / "crossborder-iq-data" / "07_synthetic_demo_data" / "providers.json"
        assert packaged.read_bytes() == repo_copy.read_bytes()


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


@needs_datasets
class TestDataTeamDatasets:
    def test_current_snapshot_file_matches_typed_rates(self) -> None:
        data = json.loads(FX_LATEST.read_text(encoding="utf-8"), parse_float=Decimal)
        assert data["quote_convention"] == "INR per 1 unit of foreign currency"
        assert data["as_of"] == "2026-12-28"
        rates = {key.split("_")[0]: entry["value"] for key, entry in data["rates"].items()}
        assert "EUR" not in rates and "AED" not in rates
        assert {c: rates[c] for c in DATA_TEAM_FX_LATEST} == DATA_TEAM_FX_LATEST

    def test_every_invoice_accounted_for_current_snapshot(self) -> None:
        """Quote all 5,500 invoices with the current integration snapshot (fx_latest.json).

        EUR has no rate there (missing_rate); GBP, SGD, AED, AUD and CAD have
        pricing disabled (pricing_not_approved). Every other invoice must get
        four quotes. No row may be skipped.
        """
        data = json.loads(FX_LATEST.read_text(encoding="utf-8"), parse_float=Decimal)
        rates = {key.split("_")[0]: entry["value"] for key, entry in data["rates"].items()}
        pricing = load_canonical_pricing()
        totals: Counter[str] = Counter()
        for path, expected, quoted in (
            (P3_INVOICES, {"GBP": 672, "SGD": 675, "AED": 631, "EUR": 629, "USD": 613,
                           "AUD": 611, "CAD": 591, "JPY": 578}, 1191),
            (DEMO_INVOICES, {"USD": 144, "EUR": 108, "JPY": 88, "SGD": 81, "GBP": 79}, 232),
        ):
            rows = read_csv(path)
            assert Counter(r["currency"] for r in rows) == expected
            outcome: Counter[tuple[str, str]] = Counter()
            for row in rows:
                result = quote_invoice_routes(
                    Invoice(row["invoice_id"], Decimal(row["amount"]), row["currency"]), rates, pricing=pricing
                )
                if result.status == AVAILABLE:
                    assert sorted(q.provider_id for q in result.quotes) == sorted(IDS.values())
                    outcome[(row["currency"], "available")] += 1
                else:
                    outcome[(row["currency"], f"unavailable:{result.unavailable_reason}")] += 1
                totals[result.status] += 1
            assert sum(outcome.values()) == len(rows)  # no row skipped
            assert outcome == Counter({
                (c, "unavailable:missing_rate" if c == "EUR"
                 else "unavailable:pricing_not_approved" if c in DISABLED else "available"): n
                for c, n in expected.items()
            })
            assert sum(n for (c, k), n in outcome.items() if k == "available") == quoted
        assert totals == Counter({AVAILABLE: 1423, UNAVAILABLE: 4077})

    def test_priority3_provider_mapping_not_demonstrated(self) -> None:
        """Priority 3 uses the same four id strings, but not providers.json pricing.

        Its normal (non-outlier) USD payments need no fee conversion, so if
        its ids meant the providers.json records their fees would match.
        None does. The mapping stays pending Data confirmation; if this test
        starts failing, the Data team has changed the set and the
        documentation must be revisited.
        """
        payments = read_csv(DATA_ROOT / "10_priority3_synthetic_data" / "priority3_payments.csv")
        labels = {r["payment_id"]: r["anomaly_type"]
                  for r in read_csv(DATA_ROOT / "10_priority3_synthetic_data" / "priority3_anomaly_labels.csv")}
        assert {r["provider_id"] for r in payments} == set(IDS.values())
        pricing = {p.provider_id: p for p in load_canonical_pricing().providers}
        normal_usd = [r for r in payments if r["currency"] == "USD" and labels[r["payment_id"]] != "fee_outlier"]
        assert len(normal_usd) == 601
        matches = 0
        for r in normal_usd:
            p, amount, rate = pricing[r["provider_id"]], Decimal(r["amount"]), Decimal(r["mid_market_rate"])
            fees = ((1 + Decimal("0.18")) * rate * (p.fixed_fee_usd + p.intermediary_fee_usd + p.percentage_fee * amount))
            matches += fees.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP) == Decimal(r["fees_incl_gst_inr"])
        assert matches == 0

    def test_demo_payments_match_data_team_costs(self) -> None:
        """Historical calculation check, separate from current availability.

        All 500 demo payments, each priced with the historical USD and
        invoice-currency rates stored on its own row, match the Data team's
        costs to the paisa. This is historical consistency only: it is not
        Data-team approval, and the per-row rates say nothing about which
        rates are approved today. Every row (GBP and SGD included, whose
        pricing is disabled) is priced with ``convert_usd_fee`` and the
        engine; for enabled currencies ``quote_invoice_routes`` must give the
        identical quote, and for disabled ones it must refuse.
        """
        pricing = load_canonical_pricing()
        rows = read_csv(DEMO_PAYMENTS)
        assert len(rows) == 500
        assert Counter(r["currency"] for r in rows) == Counter({"USD": 144, "EUR": 108, "JPY": 88, "SGD": 81, "GBP": 79})
        for row in rows:
            usd_rate, rate = Decimal(row["usd_inr_rate"]), Decimal(row["mid_market_rate"])
            p = next(c for c in pricing.providers if c.provider_id == row["provider_id"])
            convert = (lambda fee: fee) if row["currency"] == "USD" else (lambda fee: convert_usd_fee(fee, usd_rate, rate))
            config = ProviderConfig(
                p.provider_name, p.fx_markup, convert(p.fixed_fee_usd), p.percentage_fee,
                convert(p.intermediary_fee_usd), row["currency"], p.provider_id,
            )
            invoice = Invoice(row["payment_id"], Decimal(row["amount"]), row["currency"])
            chosen = calculate_payment_cost(invoice, config, rate, pricing.tax_rate)
            result = quote_invoice_routes(invoice, {"USD": usd_rate, row["currency"]: rate}, pricing=pricing)
            if row["currency"] in ENABLED:
                assert next(q.quote for q in result.quotes if q.provider_id == row["provider_id"]) == chosen
            else:
                assert result.unavailable_reason == PRICING_NOT_APPROVED
            assert chosen.fx_markup_cost_inr == Decimal(row["fx_markup_cost_inr"]), row["payment_id"]
            assert chosen.total_fee_cost_inr == Decimal(row["fees_incl_gst_inr"]), row["payment_id"]
            assert chosen.total_additional_cost_inr == Decimal(row["total_cost_inr"]), row["payment_id"]
            assert chosen.total_rupee_outlay == Decimal(row["total_debit_inr"]), row["payment_id"]
