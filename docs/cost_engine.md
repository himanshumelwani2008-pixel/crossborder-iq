# Cost Engine – Backend A, Module 1

> **Prototype notice.** CrossBorder IQ is a hackathon prototype. It does **not**
> move real money. "Bank wire", "Provider A", "Provider B" and "Provider C" are
> **fictional** routes, and every fee in this document is a made-up example,
> not real-world pricing.

Code: `backend/cost_models.py`, `backend/cost_engine.py`,
`backend/provider_configs.py` (provider configurations from the canonical
pricing file, section 18), `backend/route_quotes.py` (quotes with provider
ids for Backend C, section 18)
Tests: `tests/test_cost_engine.py`, `tests/test_provider_configs.py`,
`tests/test_route_quotes.py`

---

## 1. What the cost engine does

An Indian business has an invoice from a foreign supplier, for example
**USD 12,000**. The engine works out how many **extra rupees** each payment
route charges on top of the fair (mid-market) price. It then ranks the
routes from cheapest to most expensive.

For each provider it returns:

- FX markup cost
- fixed fee, percentage fee and intermediary bank charge
- tax on those fees
- total additional cost (all charges together)
- total rupee outlay (everything the business pays)
- true cost percentage (charges as a % of the invoice value)

## 2. Why CrossBorder IQ needs it

Providers advertise costs in different ways: "zero fees" (with a poor
exchange rate), "low rate" (with a big flat fee), and so on. These are hard
to compare by eye. The engine turns every pricing style into one number,
**rupees lost**, so routes can be compared fairly. It also shows that the
best route depends on the invoice size (see sections 15 and 16).

## 3. FX markup

The **mid-market rate** is the "real" exchange rate, halfway between buy and
sell prices, for example 83 INR per USD. Providers usually give you a slightly
worse rate and keep the difference. That hidden difference is the **FX markup**
(`m`). A markup of `0.012` (1.2%) on USD 12,000 at 83 costs
`12,000 × 83 × 0.012 = ₹11,952`.

## 4. Fixed fee

A flat charge per payment, whatever the amount (`F`), for example USD 15.
It hurts small payments most.

## 5. Percentage fee

A charge that grows with the amount (`p`), for example 0.1% of the invoice.
It hurts large payments most.

## 6. Intermediary bank charge

International wires often pass through one or more middle ("correspondent")
banks, and each one can take a fee (`I`), for example USD 25.

## 7. Tax

A tax rate (`t`, for example 18%) is charged on the **service fees**: the
fixed, percentage and intermediary fees. It is **not** charged on the
invoice amount itself or on the FX markup.

## 8. Approved formulas

| Symbol | Meaning |
|---|---|
| `A` | Invoice amount in foreign currency |
| `r` | Mid-market rate, INR per 1 unit of foreign currency |
| `m` | FX markup (decimal) |
| `p` | Percentage fee (decimal) |
| `F` | Fixed fee, in invoice currency |
| `I` | Intermediary charge, in invoice currency |
| `t` | Tax rate on fees (decimal) |

```
1. FX markup cost (INR)  = A × r × m
2. Percentage fee        = A × p                       (invoice currency)
3. Cost (INR)            = A × r × m + (1 + t) × r × (F + I + p × A)
4. True cost %           = Cost / (A × r) × 100
5. Total rupee outlay    = A × r + Cost
```

How each output field maps to the formula:

| Field | Formula |
|---|---|
| `fx_markup_cost_inr` | `A × r × m` |
| `fixed_fee_inr` | `F × r` |
| `percentage_fee_inr` | `p × A × r` |
| `intermediary_fee_inr` | `I × r` |
| `tax_amount_inr` | `t × r × (F + I + p × A)` |
| `total_fee_cost_inr` | `(1 + t) × r × (F + I + p × A)` |
| `total_additional_cost_inr` | `Cost` (formula 3) |
| `total_rupee_outlay` | formula 5 |
| `true_cost_percentage` | formula 4 |

**Rules about numbers**

- All rates are **decimals**: 1% = `Decimal("0.01")`, 18% = `Decimal("0.18")`.
- All maths uses Python's `Decimal`. Floats are rejected, because a float
  cannot store values such as `0.1` exactly.
- Nothing is rounded to paise in the middle of a calculation. Each output
  is rounded **once**, from its unrounded value: rupees to 2 places, the
  percentage to 4 places, both with `ROUND_HALF_UP` (so 0.005 becomes 0.01).
- Because each field is rounded on its own, the rounded parts can differ
  from the rounded total by up to ₹0.01. The total itself is rounded
  directly from the unrounded cost, not built from the rounded parts.

**Working precision: 50 significant digits**

- Every calculation runs inside a *local* Decimal context set to
  **50 significant digits** (`ctx.prec = 50`). The context is local, so the
  caller's own Decimal settings are never changed and never affect the
  result.
- "50 significant digits" means each intermediate result keeps up to 50
  digits, counting from the first non-zero digit. If a result needs more
  digits, Decimal rounds it at the 50th digit.
- With realistic inputs, such as amounts and rates with a few decimal places,
  every intermediate value fits easily, so the results match the formula
  exactly. All the tests use inputs like these, including a USD 1 trillion
  invoice.
- The engine does **not** promise exact results for every possible input.
  An input with more than 50 significant digits of its own, or numbers whose
  product needs more than 50 digits, will be rounded at the 50th digit
  inside the calculation. The **true cost percentage** involves a division,
  which usually has no exact decimal answer at all (for example 1/3). It is
  calculated to 50 significant digits and then rounded to 4 decimal places.
- In practice this error is many orders of magnitude smaller than one paisa,
  but it is a precision limit, not exact arithmetic.

## 9. Input format

```python
from decimal import Decimal
from backend.cost_models import Invoice, ProviderConfig

invoice = Invoice(
    invoice_id="INV001",
    amount=Decimal("12000"),
    currency="USD",          # three uppercase letters, not INR
    base_currency="INR",     # default; must be INR
)

provider = ProviderConfig(
    provider_name="Provider A",
    fx_markup=Decimal("0.001"),
    fixed_fee=Decimal("2"),
    percentage_fee=Decimal("0.01"),
    intermediary_fee=Decimal("0"),
    fee_currency="USD",      # must equal the invoice currency
)

mid_market_rate = Decimal("83")   # INR per 1 USD
tax_rate = Decimal("0.18")        # 18%
```

The provider list and the rate are **inputs**: the engine contains no
provider prices and fetches no exchange rates. Provider configurations for
USD, EUR and JPY invoices come from the canonical pricing file through
`backend/provider_configs.py` (section 18); GBP, SGD, AED, AUD and CAD are
supported by the conversion but their pricing is disabled until explicit
Data-team confirmation.

## 10. Output format

`compare_routes` returns a `CostComparison`:

| Field | Type | Meaning |
|---|---|---|
| `invoice_id` | `str` | From the invoice |
| `exchange_rate` | `Decimal` | Mid-market rate used |
| `currency` | `str` | Invoice currency |
| `quotes` | `tuple[CostQuote, ...]` | Ranked cheapest → most expensive |
| `cheapest_provider` | `str` | Name of `quotes[0]` |
| `most_expensive_provider` | `str` | Name of `quotes[-1]` |

Each `CostQuote` has: `provider_name`, `invoice_amount`, `invoice_currency`,
`mid_market_rate`, the nine calculated fields in the table in section 8, and
finally `provider_id`: the provider's canonical id copied unchanged from
`ProviderConfig.provider_id`. Both `provider_id` fields are optional and
default to `None`, so configurations built by hand, as in the examples
here, work as before; configurations from `get_provider_configs`
(section 18) always carry the id. It is never used in any calculation or in
ranking. All numbers are `Decimal`. All model objects are frozen
(read-only).

## 11. Public functions (`backend/cost_engine.py`)

| Function | What it does |
|---|---|
| `validate_invoice(invoice)` | Checks the amount is a positive `Decimal`, the currency is a valid three-letter uppercase code other than INR, the base currency is INR, and the ID is not empty. |
| `validate_provider(provider, invoice_currency)` | Checks the name is not empty, no fee is negative, `fx_markup` and `percentage_fee` are below 1, and `fee_currency` equals `invoice_currency`. |
| `validate_exchange_rate(rate)` | Checks the rate is present, a `Decimal`, and greater than zero. |
| `validate_tax_rate(tax_rate)` | Checks the tax rate is a `Decimal` from 0 to 1. |
| `calculate_fx_markup_cost(amount, rate, fx_markup)` | Returns the exact `A × r × m` (not rounded). |
| `calculate_true_cost_percentage(cost, amount, rate)` | Returns `cost / (A × r) × 100`, rounded to 4 places. |
| `calculate_payment_cost(invoice, provider, rate, tax_rate)` | Validates everything and returns one `CostQuote`. |
| `compare_routes(invoice, providers, rate, tax_rate)` | Validates everything, quotes every provider and returns a ranked `CostComparison`. |

**Ranking rule:** sort by each provider's **unrounded** total additional
cost, not the rounded `total_additional_cost_inr` you see. So if one provider
costs ₹100.001 and another ₹100.004, both show as ₹100.00, but the ₹100.001
provider still ranks first. Only when the unrounded costs are genuinely equal
are providers sorted by name, A to Z, ignoring case. The same inputs in any
order always give the same ranking. Nothing is hardcoded: the order comes
only from the calculated costs.

This means two providers can show the **same** rounded cost and still be
ranked in a definite order. The one listed first really is cheaper, by less
than a paisa.

`compare_routes` accepts **any number (one or more)** of providers. The four
routes are simply the current project setup.

## 12. Error handling

Every invalid input raises a `ValueError` with a plain message, for example:

| Problem | Message (start) |
|---|---|
| Amount 0 or negative | `Invoice amount must be greater than zero` |
| Float instead of Decimal | `amount must be a Decimal (for example Decimal('0.01'))` |
| `"usd"` or `"US"` | `... must be a three-letter uppercase currency code` |
| Base currency not INR | `Base currency must be INR` |
| Missing rate (`None`) | `Mid-market exchange rate is missing.` |
| Rate 0 or negative | `Mid-market exchange rate must be greater than zero` |
| Tax `18` instead of `0.18` | `Tax rate must be a decimal from 0 to 1` |
| `fx_markup = 1` (meant 1%) | `fx_markup must be a decimal below 1` |
| Negative fee | `Bank wire: fixed_fee cannot be negative` |
| Fee currency ≠ invoice currency | `fee_currency 'EUR' must match the invoice currency 'USD'` |
| Empty provider list | `At least one provider configuration is required.` |
| Two providers with the same name | `Duplicate provider name: 'Provider A'` |

A wrong *type* (for example a float) is caught as soon as the `Invoice` or
`ProviderConfig` is created. A wrong *value* is caught when an engine
function runs. If **any** provider in the list is invalid, the whole
comparison is rejected. The engine never fills in missing data or quietly
skips a provider.

## 13. Running the tests

From the repository root (Python 3.11 or later, plus pytest):

```bash
pip install pytest
```

```bash
python -m pytest tests/test_cost_engine.py -v
```

Use `python -m pytest`, not plain `pytest`. The `-m` form adds the repository
root to Python's import path, so `import backend` works.

The tests cover: the USD 12,000 and USD 500 examples, edge cases (zero,
negative or missing values, bad currencies, duplicates, ties, very small and
very large invoices) and financial correctness (Decimal only, single
rounding, tax on fees only, outlay, percentage, deterministic ranking).

## 14. Integration guide for Backend C

The engine is plain Python: no web framework, no database and no network
calls. Backend C owns the FastAPI app and calls the engine from it.

```python
from decimal import Decimal
from backend.cost_engine import compare_routes
from backend.cost_models import Invoice, ProviderConfig

def get_cost_comparison(invoice_data: dict, provider_rows: list[dict],
                        rate: str, tax: str):
    invoice = Invoice(
        invoice_id=invoice_data["invoice_id"],
        amount=Decimal(str(invoice_data["amount"])),
        currency=invoice_data["currency"],
    )
    providers = [
        ProviderConfig(
            provider_name=row["provider_name"],
            fx_markup=Decimal(str(row["fx_markup"])),
            fixed_fee=Decimal(str(row["fixed_fee"])),
            percentage_fee=Decimal(str(row["percentage_fee"])),
            intermediary_fee=Decimal(str(row["intermediary_fee"])),
            fee_currency=row["fee_currency"],
        )
        for row in provider_rows
    ]
    return compare_routes(invoice, providers, Decimal(rate), Decimal(tax))
```

Notes for Backend C:

- **Convert to Decimal from strings**: write `Decimal("0.01")` or
  `Decimal(str(value))`. Writing `Decimal(0.01)` copies the float's error.
- **Errors**: catch `ValueError` and return it as an HTTP 400/422 with the
  message.
- **JSON**: `dataclasses.asdict(comparison)` turns the result into a dict.
  Send Decimals as **strings** (for example `str(value)`), not floats, so
  values like `9435.44` stay exact.
- The provider list and the mid-market rate come from the data teammate's
  dataset. The tax rate is a project setting.
- **Provider list**: build it with `get_provider_configs` from the
  canonical pricing file, which also converts USD fees for the other seven
  supported currencies; or call `quote_invoice_routes`, which does all of
  it and adds provider ids. See section 18.

## 15. Worked example: USD 12,000 at ₹83, 18% tax

Invoice value `A × r = 12,000 × 83 = ₹996,000`.

| Provider | FX markup | Fees before tax | Tax (18%) | **Total cost** | True cost % | Total outlay |
|---|---:|---:|---:|---:|---:|---:|
| Bank wire | 11,952.00 | 4,316.00 | 776.88 | **17,044.88** | 1.7113 | 1,013,044.88 |
| Provider A | 996.00 | 10,126.00 | 1,822.68 | **12,944.68** | 1.2997 | 1,008,944.68 |
| Provider B | 1,992.00 | 6,308.00 | 1,135.44 | **9,435.44** | 0.9473 | 1,005,435.44 |
| Provider C | 5,976.00 | 3,818.00 | 687.24 | **10,481.24** | 1.0523 | 1,006,481.24 |

Bank wire step by step: FX `12,000 × 83 × 0.012 = 11,952`. Fees before tax
`83 × (15 + 25 + 0.001 × 12,000) = 83 × 52 = 4,316`. Tax `0.18 × 4,316 = 776.88`.
Total `11,952 + 4,316 + 776.88 = 17,044.88`.

**Ranking:** Provider B → Provider C → Provider A → Bank wire.
Provider B's large flat fee (USD 70) is small next to a big invoice, and its
markup and percentage fee are low.

## 16. Worked example: USD 500 at ₹83, 18% tax

Invoice value `500 × 83 = ₹41,500`.

| Provider | FX markup | Fees before tax | Tax (18%) | **Total cost** | True cost % | Total outlay |
|---|---:|---:|---:|---:|---:|---:|
| Bank wire | 498.00 | 3,361.50 | 605.07 | **4,464.57** | 10.7580 | 45,964.57 |
| Provider A | 41.50 | 581.00 | 104.58 | **727.08** | 1.7520 | 42,227.08 |
| Provider B | 83.00 | 5,830.75 | 1,049.54 | **6,963.29** | 16.7790 | 48,463.29 |
| Provider C | 249.00 | 954.50 | 171.81 | **1,375.31** | 3.3140 | 42,875.31 |

Provider B's exact total is ₹6,963.285, which `ROUND_HALF_UP` rounds to
₹6,963.29. (Python's default "banker's rounding" would give 6,963.28.)

**Ranking:** Provider A → Provider C → Bank wire → Provider B.
The order is almost reversed. On a small invoice, Provider B's USD 70 flat
fee becomes the biggest cost, and Provider A's tiny fixed fee wins. **The
best route depends on the invoice size**, which is why the engine
calculates rather than assuming.

## 17. Limitations and assumptions

- **Synthetic data only.** Provider names and fees are fictional.
- **Same-currency fees.** `F` and `I` must be in the invoice currency.
  Fees in another currency (for example a USD fee on a EUR invoice) are
  rejected rather than converted.
- **Canonical fees are in USD.** For EUR and JPY invoices the fixed
  and intermediary fees are converted from USD with the supplied rates
  (section 18); for GBP, SGD, AED, AUD and CAD that conversion is disabled
  until explicit Data-team confirmation. Providers that really charge in the local currency would need
  currency-specific prices in the canonical file.
- **One flat tax rate** on all service fees, supplied by the caller. Real
  Indian GST and TCS rules on foreign remittances are more complex and are
  not modelled.
- **Rate supplied by the caller.** No live rates. The engine trusts that the
  rate is INR per unit of the invoice currency.
- **One intermediary charge** per route. Real wires can pass through several
  banks, and the receiving bank may also charge.
- **Single-paisa rounding differences**: rounded components may not add up
  to the rounded total exactly (see section 8).
- **Precision limit**: calculations use 50 significant digits (see
  section 8). That is more than enough for real invoices, but it is not
  unlimited.
- Ranking is by cost only. Arrival time (Module 2) and risk (Backend B) are
  separate modules.
- `fx_markup` and `percentage_fee` must be below 1 (100%), and tax must be
  0–1. This is to catch whole-percentage mistakes such as `18` for 18%.

## 18. Provider configurations: canonical pricing and currency conversion

Code: `backend/provider_configs.py`, `backend/route_quotes.py` · Tests:
`tests/test_provider_configs.py`, `tests/test_route_quotes.py`

```
providers.json → load_canonical_pricing() → get_provider_configs() → compare_routes() → quote_invoice_routes()
(Data team,      (validated, unchanged)      (fees in invoice        (engine,            (adds provider_id,
 USD fees)                                    currency)               unchanged)          available/unavailable)
```

**The Backend C integration contract** (exact signatures, `CostQuote`
schema, example responses, errors, Data package pin, handoff rules, FX
freshness and open dependencies) is in
[backend_c_integration.md](backend_c_integration.md). This section explains
the pricing and conversion behind it.

A currency can be quoted only if all three hold:

- **Supported:** the conversion logic handles it (`SUPPORTED_CURRENCIES`:
  USD, EUR, GBP, SGD, JPY, AED, AUD, CAD).
- **Pricing enabled** (`PRICING_ENABLED_CURRENCIES`: USD, EUR, JPY). This
  is a project decision, **not Data-team approval**: no currency has
  explicit written Data-team pricing approval. USD and JPY keep their
  existing supported behaviour; EUR pricing is enabled, but EUR quotes need
  an approved, matching EUR rate. **GBP, SGD, AED, AUD and CAD are
  disabled** until explicit written Data-team confirmation, so
  `get_provider_configs` refuses them and `quote_invoice_routes` returns
  `pricing_not_approved`.
- **Rate available:** an approved, valid rate is supplied. With the shared
  snapshot `12_live_data/fx_latest.json` (2026-12-28) EUR has none.

| Currency | Supported | Explicit Data approval | Pricing | Rate in `fx_latest.json` | Quotable now |
|---|---|---|---|---|---|
| USD, JPY | Yes (USD no conversion; JPY per 1 yen) | None recorded | **Enabled** (existing behaviour preserved) | Yes | **Yes** |
| EUR | Yes | None recorded | **Enabled** (project decision) | **No** | **No**: `missing_rate` |
| GBP, SGD, AUD, CAD | Yes | None recorded | **Disabled** | Yes | **No**: `pricing_not_approved` |
| AED | Yes | None recorded | **Disabled** | **No** | **No**: `pricing_not_approved` |

Historical consistency and the Data team's written formula guidance are
described below and in
[backend_c_integration.md](backend_c_integration.md), section 6; neither is
an approval.

### Canonical pricing: one source of truth

- **Location:** `crossborder-iq-data/07_synthetic_demo_data/providers.json`.
- **Official source:** the Data package `CrossBorderIQ_Updated_2026-12-29_Updated.zip`
  (pin and verification: [backend_c_integration.md](backend_c_integration.md),
  section 2). The Data team confirms that
  there is no separate Data branch or commit.
- **Copy in this repository (not yet verified against the official ZIP):**
  taken byte for byte from `crossborder-iq-data/07_synthetic_demo_data/providers.json`
  on branch `upload/crossborder-iq-2026-12-29` (commit `8e11df9`, whose
  message says it was uploaded from a ZIP of that name). SHA-256
  `d974e36e7b82b39ec8fa37a14a17b21577eeba79c619fdeed195e84f1e7d0a74`. A
  test fails if this copy ever changes. It is byte-identical to the file in
  the unverified reference archive (a reference-package test). Whether it
  equals the file in the official package is checked by the same test once
  the official ZIP is available.
- **No other copies.** `backend/provider_configs.py` contains no fee
  values. Other backend components must use `get_provider_configs` (or
  `load_canonical_pricing`) instead of keeping their own fee tables. The
  providers in sections 15–16 and in `tests/test_cost_engine.py` are older
  fixed test examples for the engine's formula, not provider pricing.
- **Synthetic data.** The file's own note: *"Made-up providers. Not real
  companies or real prices."* Replace it with verified pricing before any
  real use.
- **Provider names.** Exactly as in the file: `Bank wire` (lower-case
  "w"), `Provider A`, `Provider B`, `Provider C`. They appear unchanged in
  `ProviderConfig.provider_name`, `CostQuote.provider_name` and
  `cheapest_provider` / `most_expensive_provider`, so API responses show
  the same text. `provider_id` (`BANK`, `PROV_A`, `PROV_B`, `PROV_C`) is
  the key: `get_provider_configs` puts it on every `ProviderConfig`, and
  the engine copies it into every `CostQuote`. Ids and names are read
  exactly as written: never trimmed, renamed or invented. The Data team owns
  them and has not formally confirmed that they are permanently stable.

Schema (fields read by `load_canonical_pricing`):

| Field | Type | Meaning |
|---|---|---|
| `gst_rate_on_fees` | number, 0–1 | Tax on service fees (0.18 = 18%); pass as `tax_rate` |
| `providers[]` | list, not empty | One entry per provider, in display order |
| `provider_id` | text, unique | Stable id: `BANK`, `PROV_A`, `PROV_B`, `PROV_C` |
| `name` | text, unique (ignoring case) | Display name: `Bank wire`, `Provider A`, `Provider B`, `Provider C` |
| `fx_markup` | number, 0 to below 1 | Markup on the mid-market rate (0.018 = 1.8%) |
| `fixed_fee_usd` | number ≥ 0 | Flat fee per payment, **in USD** |
| `percentage_fee` | number, 0 to below 1 | Share of the invoice amount (0.001 = 0.1%) |
| `intermediary_charge_usd` | number ≥ 0 | Intermediary bank charge, **in USD** |

Other fields (`note`, and `settle_min_days`, `settle_max_days`,
`cutoff_ist`, which concern arrival times) are allowed and not read here.
Numbers are parsed directly into exact `Decimal` values, never through
`float`.

Current canonical values:

| id | Name | FX markup | Fixed fee (USD) | Percentage fee | Intermediary (USD) |
|---|---|---:|---:|---:|---:|
| BANK | Bank wire | 0.018 | 15 | 0.001 | 20 |
| PROV_A | Provider A | 0.006 | 5 | 0.004 | 0 |
| PROV_B | Provider B | 0.014 | 0 | 0 | 0 |
| PROV_C | Provider C | 0.004 | 30 | 0.002 | 10 |

### Currency conversion

The engine needs `fixed_fee` and `intermediary_fee` in the **invoice
currency** (`fee_currency` must equal the invoice currency, section 17).
`get_provider_configs` converts the two USD fees:

```
fee_in_invoice_currency = fee_usd × (usd_inr_rate / invoice_inr_rate)
```

Both rates are **INR per 1 unit** of the named currency (`usd_inr_rate =
Decimal("83")` means ₹83 per USD). Example: USD 15 at ₹83/USD and ₹90/EUR
is `15 × 83 / 90 = EUR 13.8333…`, which the engine turns back into
`13.8333… × 90 = ₹1,245.00`, the same rupee cost as USD 15 × 83.

| Value | Converted? | Why |
|---|---|---|
| `fixed_fee` | **Yes**, USD → invoice currency | Amount in USD |
| `intermediary_fee` | **Yes**, USD → invoice currency | Amount in USD |
| `fx_markup` | No | A rate, not an amount |
| `percentage_fee` | No | A rate, not an amount |
| USD invoice | No conversion at all | Fees are already in USD |

- **Precision and rounding:** converted fees keep 50 significant digits and
  are **not rounded**. The engine rounds each INR result once, to 2 places
  with `ROUND_HALF_UP`, as before. Fees are converted once, here; the
  engine converts to INR once.
- **Rates required:**
  - USD invoice: `usd_inr_rate` only. `invoice_inr_rate` may be left out;
    if given it must equal `usd_inr_rate`.
  - EUR or JPY: `usd_inr_rate` and `invoice_inr_rate` (INR per 1 EUR or
    per 1 yen).
  - GBP, SGD, AED, AUD, CAD: refused before any rate is checked (pricing
    disabled).
- **JPY:** the rate is INR per **1 yen** (about 0.57), not per 100 yen. A
  per-100-yen figure (about 57) would be accepted as a valid number and give
  fees 100 times too small, so the integration layer must pass per-unit
  rates, as the Data team's files do. Example: USD 15 at ₹83/USD and
  ₹0.55/JPY is `15 × 83 / 0.55 = ¥2,263.6363…`, which costs ₹1,245.00.
- **Same as the Data team's formula guidance.** Their pack's `README.md`
  ("Cost formula", seen only in the unverified reference archive) says
  "For EUR, GBP, SGD or JPY use" `Cost = A·r·m + (1+t)·(r_usd·(F + I) + r·p·A)`.
  Converting F and I to `F·r_usd/r` and multiplying by `r` in the engine
  gives exactly that. This is written guidance on the method, **not an
  approval** of pricing for those currencies.
- **Historical consistency, not approval.** All 500 of their synthetic
  payments (USD 144, EUR 108, JPY 88, SGD 81, GBP 79), priced with their
  own per-row rates, match their FX cost, fees with GST, total cost and
  total debit to the paisa (GBP and SGD through the conversion and engine
  directly, since they are disabled). Eight rows are kept as fixed tests,
  and the full 500-row check runs whenever the Data files are present.
- **GBP and SGD: pricing disabled until explicit Data-team confirmation**,
  despite the guidance and the matching history above, because neither is
  an explicit approval.
- **AED, AUD and CAD: pricing disabled until explicit written Data-team
  approval.** They appear in no Data-priced record and in no Data formula
  guidance, and the latest Data status does not confirm approval of
  converting the USD fixed and intermediary fees into them. So no AED, AUD
  or CAD pricing is produced, even where an FX rate exists (AUD and CAD are
  in `fx_latest.json`): an available rate does not make a currency
  quotable. The conversion itself is supported and tested, and enabling a
  currency after confirmation is a change to `PRICING_ENABLED_CURRENCIES`
  only. Even then the prices would be synthetic demonstration values, not
  real-world provider prices (the file itself says *"Made-up providers. Not
  real companies or real prices."*).
- **EUR: no rate for the shared snapshot's observation date.** The shared
  snapshot `12_live_data/fx_latest.json` is observed on **2026-12-28**
  (every rate in it has `as_of` 2026-12-28), and it contains no `EUR_INR`;
  neither does `fx_last_good.json`. The package's EUR values are both dated
  **2026-12-24**, and they disagree slightly:
  - **99.3505**: `12_live_data/ecb_official_snapshot_2026-12-24.*`
    (status `CACHED`), `01_fx_rates/latest_rates_cache.json` (`cached`)
    and `latest_rates_fallback.json` (`fallback`). All are dated 2026-12-24
    and were retrieved on 2026-12-28; the source is the ECB euro reference
    rates.
  - **99.345469**: `01_fx_rates/reference_snapshot_2026-12-24.json`
    (`DATED_OFFLINE_REFERENCE_SNAPSHOT`, ECB via api.frankfurter.dev) and
    the 2026-12-24 row of `fx_inr_per_unit_daily.csv`.

  Neither matches the snapshot's 2026-12-28 observation date. Mixing ECB
  observation dates within one quote (USD from 28 Dec, EUR from 24 Dec)
  would be inconsistent, so neither value is used and no replacement is
  invented. EUR stays unavailable until a verified, approved EUR rate from
  the same ECB observation date as the shared snapshot is supplied.
  `quote_invoice_routes` does not see dates, so keeping one observation
  date per quote is the integration layer's rule.
- **No approved AED rate exists.** Checked in every FX file on the Data
  branch (table below): none contains AED. AED figures appear only as
  synthetic per-row rates in `10_priority3_synthetic_data/` (generated from
  a hard-coded base of 25.0 with noise), and as quarterly interbank rates in
  the World Bank remittance survey (`03_payment_costs/`, latest 2025 Q3).
  Neither is an FX rate source, so neither is used, and no rate is derived
  (for example from the USD peg). AED needs both an approved rate source
  and pricing approval.
- **Rates come from the Data/integration layer** (for example the Data
  team's `USD_INR` and `EUR_INR` values, which use the same "INR per 1 unit"
  convention). Nothing here, and nothing in the cost engine, fetches rates or
  calls an external service. A missing rate is an error; no rate is ever
  substituted.

### Data package and Backend C handoff

The official Data package pin (filename, revision, SHA-256), its
verification and extraction steps, the shared dataset-test procedure and the
Backend C handoff rules are in [backend_c_integration.md](backend_c_integration.md),
sections 2 and 10. The official package has not yet been verified by
Backend A.

### Data team FX sources (as seen on branch `upload/crossborder-iq-2026-12-29`; re-confirm against the verified package)

All are **INR per 1 unit** of the foreign currency (stated in each file's
`quote_convention`, or in `DATA_DICTIONARY.md` for the CSVs). JPY is per
1 yen.

| Path (under `crossborder-iq-data/`) | Fields | Date | AUD | CAD | AED |
|---|---|---|---|---|---|
| `01_fx_rates/fx_inr_per_unit_daily.csv` | `date`, then one column per currency: USD, EUR, GBP, SGD, JPY, CNY, AUD, CAD, CHF, HKD, THB, MYR, KRW | Daily, 2014-12-31 to 2026-12-24 (3,069 rows) | Yes | Yes | **No** |
| `01_fx_rates/reference_snapshot_2026-12-24.json` | `rates` keyed `USD`, `EUR`, ... | 2026-12-24 | Yes | Yes | **No** |
| `01_fx_rates/latest_rates_cache.json`, `latest_rates_fallback.json` | `rates` keyed `USD_INR`, ... with `value`, `as_of`, `status` | 2026-12-24 (`cached` / `fallback`) | Yes | Yes | **No** |
| `12_live_data/ecb_official_snapshot_2026-12-24.csv` / `.json` | `currency`, `inr_per_unit`, `observation_date`, `source`, `status`, `rate_type` | 2026-12-24 (`CACHED`, ECB) | Yes | Yes | **No** |
| `12_live_data/fx_latest.json`, `fx_last_good.json` | `rates` keyed `USD_INR`, ... | 2026-12-28 (`live`) | Yes | Yes | **No** (and no `EUR_INR`) |
| `01_fx_rates/usd_inr_fed_h10_daily.csv`, `fx_provider_comparison_daily.csv` | USD/INR only | to 2026-12-18 | – | – | – |

Per the Data team's notes these are reference rates, not rates a provider
guarantees. **The current integration snapshot is `12_live_data/fx_latest.json`.**
Choosing and approving the rate source, and its freshness, is the
integration layer's job, with the Data team (no freshness policy exists yet;
see [backend_c_integration.md](backend_c_integration.md), section 11).
Backend A only requires valid INR-per-unit Decimals and never fills a gap
from another file.

### Interfaces, errors and API contract

See [backend_c_integration.md](backend_c_integration.md): exact signatures
(section 4), `CostQuote` and result schemas (5), example responses checked
against the code (7), errors (8), dataset coverage and the historical
500-payment check (13).

### Ownership

| Area | Owner |
|---|---|
| Provider identity (`provider_id`, `name`) and seed records (`providers.json` entries) | **Data team** |
| Pricing logic, currency conversion and pricing values (fees, markups, tax rate) | **Backend A**, coordinating changes with the Data team |
| API exposing `provider_id` and `provider_name` | **Backend C**, consuming `quote_invoice_routes` (contract: [backend_c_integration.md](backend_c_integration.md)) |
| Display of provider information | **Frontend**, from Backend C's API |

Because both identity and pricing values live in one file, a pricing change
is a change to the Data team's file: Backend A proposes it through a pull
request that the Data team reviews. Backend A never edits ids or names. If
pricing ever needs fields the file lacks (for example per-currency fees),
they would be added there the same way, keeping the current fields so
existing readers still work.

### Worked examples: 1,000 units (¥150,000), 18% tax

Illustrative rates (test fixtures, **not live rates**), INR per 1 unit:
USD 83, EUR 90, GBP 105, SGD 62, JPY 0.55, AED 22.6, AUD 54, CAD 61. These
show the arithmetic only. The EUR column is **hypothetical** (no approved
EUR rate today), and the GBP, SGD, AED, AUD and CAD columns are
**hypothetical**: their pricing is disabled, so the code refuses to produce
them; they show what the conversion would give once enabled.
Total additional cost in INR:

| Provider | USD | EUR (hypothetical) | GBP (hypothetical) | SGD (hypothetical) | JPY (¥150,000) | AED (hypothetical) | AUD (hypothetical) | CAD (hypothetical) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Provider B (`PROV_B`) | 1,162.00 | 1,260.00 | 1,470.00 | 868.00 | 1,155.00 | 316.40 | 756.00 | 854.00 |
| Provider A (`PROV_A`) | 1,379.46 | 1,454.50 | 1,615.30 | 1,154.34 | 1,374.10 | 731.97 | 1,068.58 | 1,143.62 |
| Provider C (`PROV_C`) | 4,445.48 | 4,490.00 | 4,585.40 | 4,311.92 | 4,442.30 | **4,061.34** | 4,261.04 | 4,305.56 |
| Bank wire (`BANK`) | 5,019.84 | 5,154.10 | 5,441.80 | 4,617.06 | 5,010.25 | 3,861.37 | 4,463.62 | 4,597.88 |

Provider B is cheapest everywhere. Bank wire is the most expensive except
for AED 1,000 (worth only ₹22,600). On so small an invoice the flat fees
dominate: Provider C charges USD 40 in fixed and intermediary fees against
Bank wire's USD 35, and Bank wire's higher FX markup adds little.

Bank wire in EUR, in full (fees converted: EUR 13.8333… fixed, EUR
18.4444… intermediary):

| Item | Calculation | INR |
|---|---|---:|
| Invoice principal | 1,000 × 90 | 90,000.00 |
| FX markup | 1,000 × 90 × 0.018 | 1,620.00 |
| Fixed fee | (15 × 83/90) × 90 | 1,245.00 |
| Percentage fee | 0.001 × 1,000 × 90 | 90.00 |
| Intermediary fee | (20 × 83/90) × 90 | 1,660.00 |
| Tax | 0.18 × (1,245 + 90 + 1,660) | 539.10 |
| **Total additional cost** | 1,620 + 2,995 + 539.10 | **5,154.10** |
| **Total rupee outlay** | 90,000 + 5,154.10 | **95,154.10** |

Bank wire in JPY (fees converted: ¥2,263.6363… fixed, ¥3,018.1818…
intermediary):

| Item | Calculation | INR |
|---|---|---:|
| Invoice principal | 150,000 × 0.55 | 82,500.00 |
| FX markup | 150,000 × 0.55 × 0.018 | 1,485.00 |
| Fixed fee | (15 × 83/0.55) × 0.55 | 1,245.00 |
| Percentage fee | 0.001 × 150,000 × 0.55 | 82.50 |
| Intermediary fee | (20 × 83/0.55) × 0.55 | 1,660.00 |
| Tax | 0.18 × (1,245 + 82.50 + 1,660) | 537.75 |
| **Total additional cost** | 1,485 + 2,987.50 + 537.75 | **5,010.25** |
| **Total rupee outlay** | 82,500 + 5,010.25 | **87,510.25** |

`total_rupee_outlay = invoice_amount × mid_market_rate +
total_additional_cost_inr`, rounded to 2 places with `ROUND_HALF_UP`. All
32 provider-and-currency results (8 currencies × 4 providers) are checked in
`tests/test_provider_configs.py` against values worked out separately with
exact fractions (GBP, SGD, AED, AUD and CAD through `convert_usd_fee`
directly, as `get_provider_configs` refuses them).

The Backend C integration example is in
[backend_c_integration.md](backend_c_integration.md), section 9.
