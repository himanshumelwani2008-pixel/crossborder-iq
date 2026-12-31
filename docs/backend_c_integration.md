# Backend C integration contract (Backend A, Module 3)

This is the contract Backend C builds against: the exact Python interfaces
Backend A provides, what they return, how they fail, and which currencies
can be quoted today. Everything here describes code on branch
`backend-a/multi-currency-config` (PR #3). The example responses (section 7)
and the integration example (section 9) are checked against the real code
by `tests/test_route_quotes.py`.

Backend C's own integration and tests are Backend C's to report. Nothing
here says they have been done.

## 1. Status at a glance

| Item | Status |
|---|---|
| Provider pricing source | One file, `crossborder-iq-data/07_synthetic_demo_data/providers.json`, read by `backend/provider_configs.py`. Synthetic demonstration values, not real prices. |
| Provider identities | `BANK` / `Bank wire`, `PROV_A` / `Provider A`, `PROV_B` / `Provider B`, `PROV_C` / `Provider C`, exactly as in the file. Owned by the Data team; **not formally confirmed as permanently stable**. |
| `provider_id` and `provider_name` on every quote | **Done.** Every `CostQuote` priced from `providers.json` carries both. |
| Supported currencies (conversion logic exists) | USD, EUR, GBP, SGD, JPY, AED, AUD, CAD |
| Explicit written Data-team pricing approval | **None recorded, for any currency** (section 6) |
| Pricing enabled (project decision) | USD, EUR, JPY (`PRICING_ENABLED_CURRENCIES`) |
| Pricing disabled until explicit Data-team confirmation | **GBP, SGD, AED, AUD, CAD**: always `unavailable` / `pricing_not_approved` |
| Quotable with the shared snapshot `fx_latest.json` (2026-12-28) | **USD, JPY**. EUR: `missing_rate` (no EUR rate in the snapshot) |
| Official Data package `CrossBorderIQ_Updated_2026-12-29_Updated.zip` | **Not verified**: not available to Backend A (section 2) |

## 2. Data package: pin and provenance

Backend A and Backend C must use **one identical Data package**:

| | Official package (pinned) | Reference archive (unverified) |
|---|---|---|
| File | `CrossBorderIQ_Updated_2026-12-29_Updated.zip` | `NOT-OFFICIAL_crossborder-iq-data_from-upload-branch_8e11df9.zip` |
| Revision | 2026-12-29 | Contents of branch `upload/crossborder-iq-2026-12-29`, commit `8e11df9`, folder `crossborder-iq-data/`, zipped by Backend A |
| SHA-256 | `ea3452d573e826e4c0fc4fb4793627ddf0de3355b6a6e7e0d90482067cb98922` (from the Data team) | `90edd49b1923f87a469e0b370ff4a937720b3da5f8c09fa5cdb3bc9fecd9ee1c` (calculated) |
| Status | **Not verified.** Backend A has never had this file, so its checksum has not been calculated. | **Not the official package; not approved by Data.** The checksums differ, and re-zipping files can never reproduce the official checksum. Used only for inspection and exploratory "reference-package" tests. |

Facts about Data files in this document (FX snapshot contents, dataset
counts, Priority 3 evidence) come from the reference archive and must be
re-confirmed on the official package once it is available.

**Procedure for both teams, once the official ZIP is available:**

1. Verify before extracting. Use only the archive with exactly this name,
   and stop if the hash differs. Never substitute another archive.

   ```bash
   sha256sum CrossBorderIQ_Updated_2026-12-29_Updated.zip
   ```

   ```powershell
   Get-FileHash .\CrossBorderIQ_Updated_2026-12-29_Updated.zip -Algorithm SHA256
   ```

   The output must be `ea3452d573e826e4c0fc4fb4793627ddf0de3355b6a6e7e0d90482067cb98922`
   (PowerShell prints it in upper case; compare ignoring case).
2. Extract outside the repository, so the package is never committed, and
   do not edit the extracted files:

   ```bash
   mkdir -p ~/crossborder-data && unzip -q CrossBorderIQ_Updated_2026-12-29_Updated.zip -d ~/crossborder-data
   ```

   ```powershell
   Expand-Archive .\CrossBorderIQ_Updated_2026-12-29_Updated.zip -DestinationPath $HOME\crossborder-data
   ```

3. Run the full suite against it from the repository root.
   `CROSSBORDER_DATA_ZIP` is the archive; `CROSSBORDER_DATA_DIR` is the
   extracted folder that directly contains `07_synthetic_demo_data/`.

   ```bash
   CROSSBORDER_DATA_ZIP=/path/to/CrossBorderIQ_Updated_2026-12-29_Updated.zip \
   CROSSBORDER_DATA_DIR=~/crossborder-data/<folder containing 07_synthetic_demo_data> \
   python -m pytest tests/ -v
   ```

   ```powershell
   $env:CROSSBORDER_DATA_ZIP = "C:\path\to\CrossBorderIQ_Updated_2026-12-29_Updated.zip"
   $env:CROSSBORDER_DATA_DIR = "$HOME\crossborder-data\<folder containing 07_synthetic_demo_data>"
   python -m pytest tests/ -v
   ```

   This enables the checksum test, the test that the package's
   `providers.json` equals the repository copy, the snapshot and
   5,500-invoice coverage tests, the Priority 3 evidence test and the
   historical 500-payment check. Without the variables each is reported as
   **skipped**, with the reason: a skipped run is not a verification.
4. A new package revision needs a new pin here, agreed with the Data team.

Exploratory run on the reference archive (label results "reference
package", never "official package"): set only `CROSSBORDER_DATA_DIR` to its
extracted `crossborder-iq-data/` folder. Setting `CROSSBORDER_DATA_ZIP` to
it makes the checksum test fail, as it should.

## 3. Public interface overview

| Interface | Module | Public for Backend C? |
|---|---|---|
| `quote_invoice_routes` | `backend.route_quotes` | **Yes: the main entry point** |
| `available_currencies` | `backend.route_quotes` | **Yes** |
| `RouteQuotes`, `ProviderQuote` and the status / reason constants | `backend.route_quotes` | **Yes** (result types) |
| `CostQuote`, `Invoice` | `backend.cost_models` | **Yes** (data types) |
| `load_canonical_pricing` | `backend.provider_configs` | Yes, read-only (provider list, tax rate) |
| `get_canonical_provider` | `backend.provider_configs` | Yes, read-only (one provider by id) |
| `SUPPORTED_CURRENCIES`, `PRICING_ENABLED_CURRENCIES` | `backend.provider_configs` | Yes, read-only constants |
| `pricing_approval(currency)` and its four status constants | `backend.provider_configs` | **Yes**: the only pricing policy. `"project_supported_unconfirmed"` (USD, EUR, JPY), `"pending_data_confirmation"` (GBP, SGD), `"pending_written_approval"` (AED, AUD, CAD), `"unsupported"`. No value means Data-approved |
| `load_fx_snapshot` | `backend.fx_snapshot` | Yes, for the API layer: reads and checks the canonical snapshot (section 11) |
| `get_provider_configs` + `compare_routes` | `backend.provider_configs`, `backend.cost_engine` | Lower level: prefer `quote_invoice_routes`, which calls them |
| `convert_usd_fee`, `pricing_not_approved_message` | `backend.provider_configs` | Internal building blocks, not needed by Backend C |
| Names starting with `_` | any | Internal |

All amounts and rates are `decimal.Decimal`; floats are rejected. Rates are
**INR per 1 unit** of the named currency (JPY: per **1 yen**, about 0.575,
not per 100 yen).

## 4. Function reference

### 4.1 Provider configuration loader: `load_canonical_pricing`

```python
from backend.provider_configs import load_canonical_pricing

def load_canonical_pricing(path: str | Path | None = None) -> CanonicalPricing
```

- **Parameters:** `path`: the file to read; default `DEFAULT_PROVIDERS_PATH`
  (the canonical `providers.json`). Backend C should use the default.
- **Returns:** `CanonicalPricing(providers: tuple[CanonicalProvider, ...], tax_rate: Decimal, source: Path)`,
  providers in file order. `CanonicalProvider(provider_id: str, provider_name: str, fx_markup: Decimal, fixed_fee_usd: Decimal, percentage_fee: Decimal, intermediary_fee_usd: Decimal)`.
- **Example:** `load_canonical_pricing().tax_rate == Decimal("0.18")`;
  `[p.provider_id for p in load_canonical_pricing().providers] == ["BANK", "PROV_A", "PROV_B", "PROV_C"]`.
- **Exceptions:** `ValueError` if the file is missing or unreadable, is not
  valid JSON (or contains `NaN`/`Infinity` or a repeated key), or breaks a
  rule: missing field, non-numeric or negative value, a rate of 1 or more,
  no providers, an id with spaces or other characters outside letters,
  digits, `_`, `-` and `.`, text with leading or trailing spaces, or a
  repeated id or name.
- **Rates:** none needed.

### 4.2 Provider lookup: `get_canonical_provider`

```python
from backend.provider_configs import get_canonical_provider

def get_canonical_provider(provider_id: str, pricing: CanonicalPricing | None = None) -> CanonicalProvider
```

- **Parameters:** `provider_id`: exact, case-sensitive id. `pricing`:
  default `load_canonical_pricing()`.
- **Returns:** the matching `CanonicalProvider` (USD fees as in the file).
- **Example output:**
  `get_canonical_provider("PROV_A")` returns
  `CanonicalProvider(provider_id='PROV_A', provider_name='Provider A', fx_markup=Decimal('0.006'), fixed_fee_usd=Decimal('5'), percentage_fee=Decimal('0.004'), intermediary_fee_usd=Decimal('0'))`.
- **Exceptions:** `ValueError("Unknown provider_id 'bank'. Known provider ids: BANK, PROV_A, PROV_B, PROV_C.")`.
  Nothing is trimmed or normalised, so `"bank"`, `" BANK"` and `"Bank wire"`
  are all unknown. Also `ValueError` for a non-text id, a `pricing` that is
  not a `CanonicalPricing`, or an invalid file.
- **Rates:** none needed.

### 4.3 Pricing calculation: `get_provider_configs` (+ `compare_routes`)

```python
from backend.provider_configs import get_provider_configs
from backend.cost_engine import compare_routes

def get_provider_configs(
    currency: str,
    *,
    usd_inr_rate: Decimal,
    invoice_inr_rate: Decimal | None = None,
    pricing: CanonicalPricing | None = None,
) -> list[ProviderConfig]

def compare_routes(
    invoice: Invoice,
    providers: Sequence[ProviderConfig],
    mid_market_rate: Decimal,
    tax_rate: Decimal,
) -> CostComparison
```

- **What it does:** builds one `ProviderConfig` per canonical provider for
  an invoice in `currency`. Fixed and intermediary fees are converted from
  USD with `fee_invoice = fee_usd × usd_inr_rate / invoice_inr_rate`
  (unrounded, 50 significant digits); `fx_markup` and `percentage_fee` are
  copied unchanged; USD needs no conversion. Each config carries
  `provider_id`, which `compare_routes` copies into each `CostQuote`.
- **Parameters:** `currency` in `PRICING_ENABLED_CURRENCIES` (USD, EUR, JPY);
  `usd_inr_rate` always; `invoice_inr_rate` for every currency except USD
  (for USD it may be omitted; if given it must equal `usd_inr_rate`).
- **Returns:** `list[ProviderConfig]` in file order. Pass it to
  `compare_routes(invoice, configs, invoice_inr_rate, pricing.tax_rate)`,
  which returns
  `CostComparison(invoice_id, exchange_rate, currency, quotes: tuple[CostQuote, ...], cheapest_provider, most_expensive_provider)`
  ranked cheapest first (the two provider fields are names).
- **Example:** `get_provider_configs("JPY", usd_inr_rate=Decimal("93.4958321626"), invoice_inr_rate=Decimal("0.5750979376"))[0]`
  is `ProviderConfig(provider_name='Bank wire', fx_markup=Decimal('0.018'), fixed_fee=Decimal('2438.6063…'), percentage_fee=Decimal('0.001'), intermediary_fee=Decimal('3251.4751…'), fee_currency='JPY', provider_id='BANK')`.
- **Exceptions (all `ValueError`), checked in this order:**
  1. malformed code: `currency must be a three-letter uppercase currency code …`
  2. unsupported: `Unsupported currency 'CNY'. Supported currencies: USD, EUR, GBP, SGD, JPY, AED, AUD, CAD.`
  3. **pricing disabled (GBP, SGD, AED, AUD, CAD), whatever rates are given:**
     `AUD provider pricing is not approved: converting the USD fixed and intermediary fees into AUD awaits written Data-team approval. No fees or quotes are produced.`
  4. rate missing: `EUR/INR rate is missing (INR per 1 unit, as a Decimal).`
  5. rate invalid: zero, negative, NaN, Infinity (`… must be greater than zero …`,
     `… must be a finite number …`) or not a `Decimal` (`… must be a Decimal such as Decimal('83'), got float.`)
  6. invalid pricing file (as in 4.1).
- **Missing rate:** raises; nothing is substituted. Backend C should use
  `quote_invoice_routes`, which turns these cases into `unavailable` results.

### 4.4 Main entry point: `quote_invoice_routes`

```python
from backend.route_quotes import quote_invoice_routes

def quote_invoice_routes(
    invoice: Invoice,
    inr_rates: Mapping[str, Decimal],
    *,
    pricing: CanonicalPricing | None = None,
) -> RouteQuotes
```

- **Parameters:** `invoice`: `Invoice(invoice_id: str, amount: Decimal, currency: str)`.
  `inr_rates`: INR per 1 unit, for example `{"USD": Decimal("93.4958321626"), "JPY": Decimal("0.5750979376")}`;
  USD is always needed (canonical fees are in USD), plus the invoice
  currency's rate, which is the `mid_market_rate`. Other entries are
  ignored. `pricing`: default `load_canonical_pricing()`.
- **Returns:** `RouteQuotes` (section 5). Either `status == "available"`
  with all four providers ranked cheapest first by unrounded cost, or
  `status == "unavailable"` with no quotes, no ranking, an
  `unavailable_reason` and a `message`. Always all providers or none.
- **Unavailable reasons, checked in this order:**

  | Reason | When |
  |---|---|
  | `unsupported_currency` | Currency is not one of the eight supported |
  | `pricing_not_approved` | GBP, SGD, AED, AUD or CAD (pricing disabled), whatever rates are given |
  | `missing_rate` | USD or invoice-currency rate absent or `None` |
  | `invalid_rate` | Rate zero, negative, NaN, Infinity or not a `Decimal` |

- **Exceptions:** `ValueError` only for a bad request or bad configuration:
  invalid invoice (empty id, amount ≤ 0, lower-case or `INR` currency, not
  an `Invoice`), `inr_rates` not a mapping, `pricing` not a
  `CanonicalPricing`, or an invalid pricing file.
- **Example output:** section 7.

### 4.5 `available_currencies`

```python
from backend.route_quotes import available_currencies

def available_currencies(inr_rates: Mapping[str, Decimal]) -> tuple[str, ...]
```

- **Returns:** the currencies that `quote_invoice_routes` would quote with
  these rates, in `SUPPORTED_CURRENCIES` order: pricing enabled **and** a
  valid USD rate **and** a valid rate for that currency. Empty if the USD
  rate is missing or invalid.
- **Example:** with the `fx_latest.json` rates
  (USD, GBP, SGD, JPY, AUD, CAD) it returns `("USD", "JPY")`. It cannot
  tell whether a rate is approved or from the right observation date: the
  caller must pass only such rates.
- **Exceptions:** `ValueError` if `inr_rates` is not a mapping.
- **Missing rate:** the currency is simply left out. It checks only the
  rates given; it never reads files or fills gaps.

## 5. `CostQuote` and result schemas

`CostQuote` (`backend.cost_models`, frozen dataclass), field order as declared:

| # | Field | Type | Meaning |
|---:|---|---|---|
| 1 | `provider_name` | `str` | Display name, exactly as in `providers.json` |
| 2 | `invoice_amount` | `Decimal` | `A`, invoice amount in the invoice currency |
| 3 | `invoice_currency` | `str` | Invoice currency code |
| 4 | `mid_market_rate` | `Decimal` | `r`, INR per 1 unit of the invoice currency |
| 5 | `fx_markup_cost_inr` | `Decimal` | `A × r × m` |
| 6 | `fixed_fee_inr` | `Decimal` | `F × r`, before tax |
| 7 | `percentage_fee_inr` | `Decimal` | `p × A × r`, before tax |
| 8 | `intermediary_fee_inr` | `Decimal` | `I × r`, before tax |
| 9 | `tax_amount_inr` | `Decimal` | `t × r × (F + I + p × A)` |
| 10 | `total_fee_cost_inr` | `Decimal` | `(1 + t) × r × (F + I + p × A)` |
| 11 | `total_additional_cost_inr` | `Decimal` | FX markup cost + total fee cost (the cost of paying) |
| 12 | `total_rupee_outlay` | `Decimal` | `A × r` + total additional cost |
| 13 | `true_cost_percentage` | `Decimal` | total additional cost ÷ (`A × r`) × 100 |
| 14 | `provider_id` | `str \| None` | Canonical id, such as `PROV_A`. Always set for quotes priced from `providers.json`; `None` only for a hand-built `ProviderConfig` without an id |

`*_inr` fields are rounded to 2 places and `true_cost_percentage` to 4,
both `ROUND_HALF_UP`, each from its own unrounded value. `provider_id` was
appended last with a default, so existing code that builds or reads
`CostQuote` and `ProviderConfig` is unaffected; it is never used in any
calculation or in ranking.

`ProviderQuote(provider_id: str, provider_name: str, quote: CostQuote)`:
`provider_id == quote.provider_id` and `provider_name == quote.provider_name`.

`RouteQuotes`:

| Field | Type | Available | Unavailable |
|---|---|---|---|
| `invoice_id` | `str` | invoice id | invoice id |
| `invoice_currency` | `str` | code | code |
| `status` | `str` | `"available"` | `"unavailable"` |
| `quotes` | `tuple[ProviderQuote, ...]` | 4, cheapest first | `()` |
| `cheapest_provider_id` | `str \| None` | first quote's id | `None` |
| `most_expensive_provider_id` | `str \| None` | last quote's id | `None` |
| `unavailable_reason` | `str \| None` | `None` | one of the four reasons |
| `message` | `str \| None` | `None` | plain explanation |
| `pricing_approval` | `str \| None` | `"project_supported_unconfirmed"` | `pricing_approval(currency)`; set on every result from `quote_invoice_routes` |

`RouteQuotes.to_dict()` gives the JSON-safe response body: Decimals become
exact strings (never JSON floats), keys are in a fixed order (`pricing_approval`
follows `status`), and each
quote has `provider_id` and `provider_name` first, then fields 2–13 above.

Constants: `AVAILABLE = "available"`, `UNAVAILABLE = "unavailable"`,
`UNSUPPORTED_CURRENCY`, `PRICING_NOT_APPROVED`, `MISSING_RATE`,
`INVALID_RATE` (values as in the reason table).

## 6. Currency availability and pricing policy

Four things are kept apart: what the code supports, what historical
records are consistent with, what the Data team wrote as formula guidance,
and what the Data team explicitly approved. **No explicit written Data-team
pricing approval exists for any currency**: none was found in this
repository, any of its branches, its pull-request discussions or the
reference archive.

| Currency | Supported | Historical consistency (reference archive) | Data-written formula guidance (reference archive) | Explicit Data approval | Pricing | Rate in `fx_latest.json` | Quotable now |
|---|---|---|---|---|---|---|---|
| USD | Yes, no conversion | 144/144 payments match | `providers.json` fees are in USD; the formula "equals your formula" for USD | **None recorded** | **Enabled**: preserves existing supported behaviour (project instruction) | Yes | **Yes** |
| JPY | Yes, rate per 1 yen | 88/88 match | Named | **None recorded** | **Enabled**: preserves existing supported behaviour (project instruction) | Yes | **Yes** |
| EUR | Yes | 108/108 match | Named | **None recorded** | **Enabled** (project decision); quotes need an approved, matching EUR rate | **No** | **No**: `missing_rate` |
| GBP | Yes | 79/79 match | Named | **None recorded** | **Disabled** until explicit confirmation | Yes | **No**: `pricing_not_approved` |
| SGD | Yes | 81/81 match | Named | **None recorded** | **Disabled** until explicit confirmation | Yes | **No**: `pricing_not_approved` |
| AUD, CAD | Yes | No Data-priced records | Not mentioned | **None recorded** | **Disabled** until explicit written approval | Yes | **No**: `pricing_not_approved` |
| AED | Yes | No Data-priced records | Not mentioned | **None recorded** | **Disabled** until explicit written approval | **No** (no approved source) | **No**: `pricing_not_approved` |

- **Data-written formula guidance** is the reference archive's `README.md`,
  section "Cost formula": *"For EUR, GBP, SGD or JPY use: Cost (INR) =
  A\*r\*m + (1+t) \* ( r_usd\*(F + I) + r\*p\*A )"*. It describes the method; it
  is not an approval record.
- **Historical consistency** means the Data team's 500 synthetic demo
  payments, priced with their own per-row rates, match Backend A's
  calculation to the paisa (section 13). It shows the arithmetic agrees; it
  is not approval.
- **Enabled status is a project decision**, not Data approval: USD and JPY
  keep their existing supported behaviour; EUR pricing is enabled, but EUR
  is quotable only once the integration layer supplies an approved EUR rate
  from the same ECB observation date as the snapshot.
- **Both kinds of evidence come only from the unverified reference archive**
  (section 2), not from the official package.
- **An available FX rate does not make a currency quotable.** GBP, SGD, AUD
  and CAD have rates and are still refused.
- **EUR.** The snapshot has no `EUR_INR`. The package's EUR values
  (99.3505, ECB cached; 99.345469, ECB via Frankfurter) are both dated
  2026-12-24 and must not be mixed with the 2026-12-28 snapshot. The code
  cannot see rate dates or approvals: it quotes EUR for any valid EUR rate
  it is given, so supplying only an approved, matching rate is the
  integration layer's responsibility.
- **Enabling GBP, SGD, AED, AUD or CAD** after explicit Data-team
  confirmation is a one-line change to `PRICING_ENABLED_CURRENCIES` in
  `backend/provider_configs.py` (plus tests and docs), made by Backend A;
  AED also needs an approved rate source.

## 7. Example responses

Real `RouteQuotes.to_dict()` output with the shared snapshot `fx_latest.json`
(USD 93.4958321626, JPY 0.5750979376, GBP 119.4971150854 INR per unit).

JPY 400,000 (available):

```json
{
  "invoice_id": "INV-2041",
  "invoice_currency": "JPY",
  "status": "available",
  "pricing_approval": "project_supported_unconfirmed",
  "unavailable_reason": null,
  "message": null,
  "cheapest_provider_id": "PROV_A",
  "most_expensive_provider_id": "BANK",
  "quotes": [
    {
      "provider_id": "PROV_A",
      "provider_name": "Provider A",
      "invoice_amount": "400000",
      "invoice_currency": "JPY",
      "mid_market_rate": "0.5750979376",
      "fx_markup_cost_inr": "1380.24",
      "fixed_fee_inr": "467.48",
      "percentage_fee_inr": "920.16",
      "intermediary_fee_inr": "0.00",
      "tax_amount_inr": "249.77",
      "total_fee_cost_inr": "1637.41",
      "total_additional_cost_inr": "3017.65",
      "total_rupee_outlay": "233056.82",
      "true_cost_percentage": "1.3118"
    },
    {
      "provider_id": "PROV_B",
      "provider_name": "Provider B",
      "invoice_amount": "400000",
      "invoice_currency": "JPY",
      "mid_market_rate": "0.5750979376",
      "fx_markup_cost_inr": "3220.55",
      "fixed_fee_inr": "0.00",
      "percentage_fee_inr": "0.00",
      "intermediary_fee_inr": "0.00",
      "tax_amount_inr": "0.00",
      "total_fee_cost_inr": "0.00",
      "total_additional_cost_inr": "3220.55",
      "total_rupee_outlay": "233259.72",
      "true_cost_percentage": "1.4000"
    },
    {
      "provider_id": "PROV_C",
      "provider_name": "Provider C",
      "invoice_amount": "400000",
      "invoice_currency": "JPY",
      "mid_market_rate": "0.5750979376",
      "fx_markup_cost_inr": "920.16",
      "fixed_fee_inr": "2804.87",
      "percentage_fee_inr": "460.08",
      "intermediary_fee_inr": "934.96",
      "tax_amount_inr": "755.98",
      "total_fee_cost_inr": "4955.90",
      "total_additional_cost_inr": "5876.05",
      "total_rupee_outlay": "235915.23",
      "true_cost_percentage": "2.5544"
    },
    {
      "provider_id": "BANK",
      "provider_name": "Bank wire",
      "invoice_amount": "400000",
      "invoice_currency": "JPY",
      "mid_market_rate": "0.5750979376",
      "fx_markup_cost_inr": "4140.71",
      "fixed_fee_inr": "1402.44",
      "percentage_fee_inr": "230.04",
      "intermediary_fee_inr": "1869.92",
      "tax_amount_inr": "630.43",
      "total_fee_cost_inr": "4132.82",
      "total_additional_cost_inr": "8273.53",
      "total_rupee_outlay": "238312.70",
      "true_cost_percentage": "3.5966"
    }
  ]
}
```

GBP 2,500 (rate present, pricing disabled; SGD, AED, AUD and CAD give the same shape):

```json
{
  "invoice_id": "INV-2042",
  "invoice_currency": "GBP",
  "status": "unavailable",
  "pricing_approval": "pending_data_confirmation",
  "unavailable_reason": "pricing_not_approved",
  "message": "GBP provider pricing is not approved: converting the USD fixed and intermediary fees into GBP awaits written Data-team approval. No fees or quotes are produced.",
  "cheapest_provider_id": null,
  "most_expensive_provider_id": null,
  "quotes": []
}
```

EUR 2,500 (pricing enabled, no rate in the snapshot):

```json
{
  "invoice_id": "INV-2043",
  "invoice_currency": "EUR",
  "status": "unavailable",
  "pricing_approval": "project_supported_unconfirmed",
  "unavailable_reason": "missing_rate",
  "message": "EUR/INR rate is missing (INR per 1 EUR); no rate is assumed.",
  "cheapest_provider_id": null,
  "most_expensive_provider_id": null,
  "quotes": []
}
```

## 8. Errors

| Problem | Behaviour |
|---|---|
| Invoice invalid (empty id, amount ≤ 0, `"usd"`, `"INR"`) | `ValueError` from `quote_invoice_routes`: a bad request (HTTP 422) |
| `inr_rates` not a mapping; rate text that is not a number (caught by Backend C when converting to `Decimal`) | `ValueError`: a bad request |
| Pricing file missing or invalid | `ValueError`: a server configuration error |
| Unsupported currency, pricing not approved, missing or invalid rate | `RouteQuotes` with `status: "unavailable"`, never an exception from `quote_invoice_routes` |
| Unknown provider id | `ValueError` from `get_canonical_provider` |

## 9. Integration example

```python
from decimal import Decimal
from typing import Any

from backend.cost_models import Invoice
from backend.route_quotes import quote_invoice_routes


def cost_comparison(invoice_data: dict[str, Any], inr_rates: dict[str, str]) -> dict[str, Any]:
    """Quote every provider for one invoice, as a JSON-safe dict.

    inr_rates: INR per 1 unit of each currency, as text, all from one
    approved snapshot, e.g. {"USD": "93.4958321626", "JPY": "0.5750979376"}.
    Raises ValueError for a bad request (invalid invoice or rate text).
    """
    try:
        invoice = Invoice(
            invoice_id=str(invoice_data["invoice_id"]),
            amount=Decimal(str(invoice_data["amount"])),
            currency=str(invoice_data["currency"]),
        )
        rates = {code: Decimal(text) for code, text in inr_rates.items()}
    except ArithmeticError:  # decimal.InvalidOperation for text like "eighty"
        raise ValueError("amount and rates must be decimal text such as '83'.") from None
    return quote_invoice_routes(invoice, rates).to_dict()
```

- Return the dict as the response body. `"status": "unavailable"` is a
  valid answer, so it can go back with HTTP 200 and its `message`; the
  choice of status code is Backend C's.
- Catch `ValueError` and return HTTP 422 with its message.
- Show `provider_name` to users; store and join on `provider_id`.

## 10. Backend C rules (handoff)

1. Use only `CrossBorderIQ_Updated_2026-12-29_Updated.zip`, verify its
   SHA-256 against section 2 **before** extracting it, use the same
   extracted revision as Backend A, and run the dataset tests against it.
2. Do not keep provider prices, fees, markups, the tax rate or any fee
   formula. Call `quote_invoice_routes` (and `available_currencies`); read
   provider details only through `load_canonical_pricing` or
   `get_canonical_provider`.
3. Keep `provider_id` and `provider_name` exactly as returned: no renaming,
   trimming, case changes or mapping of other identifiers onto them
   (section 12).
4. Pass rates as INR per 1 unit (JPY per 1 yen), all from **one approved
   snapshot with one observation date** per comparison. Leave out a
   currency that has no approved rate in that snapshot; never fill it from
   a cached, fallback or older file.
5. Pass `unavailable` results through explicitly with their
   `unavailable_reason` and `message`. Never present EUR, GBP, SGD, AED, AUD or CAD
   as quotable while the result says `unavailable`; `available_currencies`
   gives the list to offer.
6. Do not re-rank or re-round: quotes are already ranked by unrounded cost,
   and amounts are exact decimal strings.

## 11. FX sources and freshness

Backend A's pricing code takes rates only from its caller: it reads no FX
file, calls no service and contains no rate value (enforced by tests). The
one exception is `backend/fx_snapshot.py`, which reads only the canonical
snapshot for the API layer and checks base, convention, live status, ECB
source and a single observation date, ignores AED and parses values as
`Decimal`. It applies **no age limit unless its caller passes `max_age`**,
and reports `freshness_policy: "not_established"` otherwise. The shared
snapshot is `12_live_data/fx_latest.json`. `01_fx_rates/LIVE_DATA_SCHEMA.md`
(schema version 1) documents each `rates` entry, keyed like `USD_INR`, as
`name`, numeric `value`, `as_of` (observation date), `fetched_at`, `source`
and `status`, in INR per one unit. `fx_latest.json` itself also carries
`base`, `quote_convention` ("INR per 1 unit of foreign currency"),
`source_url` and `rate_type`, at the top level and per rate, which the
schema document does not describe. The schema document says the refresh
derives all rates from one EUR-base ECB observation set; why `EUR_INR` is
nevertheless absent from the snapshot is a question for the Data team.

**Not yet established by the Data team**, so not decided here:

- the maximum permitted age of a rate, and how often the snapshot is updated;
- when, if ever, `latest_rates_cache.json`, `latest_rates_fallback.json` or
  `fx_last_good.json` may be used (they are never used automatically);
- the final EUR integration source;
- an approved AED/INR source.

`quote_invoice_routes` does not see `as_of`, `status` or `source`, so it
cannot judge freshness. Until a policy exists, the integration layer must
pass only rates from the approved shared snapshot, and leave out (rather
than substitute) any rate it does not accept; Backend A then returns
`missing_rate` explicitly. No freshness threshold is invented here; the API
enforces one only if `CBIQ_FX_MAX_AGE_HOURS` is set.

## 12. Priority 3 provider mapping: pending Data confirmation

`10_priority3_synthetic_data/priority3_payments.csv` uses the same four id
strings (`BANK` 1,223, `PROV_A` 1,224, `PROV_B` 1,300, `PROV_C` 1,253
payments), but equivalence with the `providers.json` records is **not
demonstrated** and is **pending Data confirmation**:

- Its data dictionary calls them "BANK or hypothetical provider
  identifiers" and does not refer to `providers.json`.
- Its fees are not `providers.json` pricing. USD payments need no fee
  conversion, so they can be checked directly: of the 601 USD payments not
  labelled `fee_outlier`, **none** matches `providers.json` fees (for
  example, Priority 3 charges `PROV_B` fees, while `providers.json` gives
  `PROV_B` none).
- It has no `usd_inr_rate` column, so non-USD fees cannot be checked.

So Priority 3 `provider_id` values must not be treated as, or joined to,
the canonical providers' pricing. The evidence is kept as a reference-package
test (`test_priority3_provider_mapping_not_demonstrated`).

## 13. Dataset tests and coverage

Computed on the **reference archive** (section 2), not the official package.

Current availability with `fx_latest.json`:

| Dataset | Rows | Quoted (USD, JPY) | EUR `missing_rate` | GBP / SGD / AED / AUD / CAD `pricing_not_approved` | Skipped |
|---|---:|---:|---:|---:|---:|
| `10_priority3_synthetic_data/priority3_invoices.csv` | 5,000 | 1,191 | 629 | 672 / 675 / 631 / 611 / 591 | 0 |
| `07_synthetic_demo_data/invoices.csv` | 500 | 232 | 108 | 79 / 81 / 0 / 0 / 0 | 0 |
| **Both** | **5,500** | **1,423** | **737** | **3,340** | **0** |

Historical calculation check (separate from availability): each of the 500
demo payments carries its own historical USD and invoice-currency rates
(USD 144, EUR 108, JPY 88, SGD 81, GBP 79). Priced with those per-row
rates, all 500 match the Data team's FX cost, fees with GST, total cost and
total debit to the paisa. GBP and SGD rows are priced through the
conversion and engine directly, because `quote_invoice_routes` refuses
them. This is historical consistency: it validates the arithmetic, and is
neither Data-team approval nor a statement about which rates are approved
today.

## 14. Open external dependencies

| Dependency | Owner | Blocks |
|---|---|---|
| The official ZIP, so its SHA-256 can be verified and the dataset tests run on it | Data team | Official verification of every Data fact in this document |
| Explicit written pricing confirmation for GBP and SGD | Data team | Quoting GBP, SGD |
| Explicit written approval of converted USD fees for AED, AUD, CAD | Data team | Quoting AED, AUD, CAD |
| Explicit written pricing approval for USD, EUR, JPY (enabled today by project decision only) | Data team | Nothing in code; records the approval status |
| A verified EUR rate with the same ECB observation date as the shared snapshot (and why `EUR_INR` is absent from it) | Data team / integration layer | Quoting EUR |
| An approved AED/INR source and rate | Data team | Quoting AED (with the approval above) |
| FX freshness policy (maximum age, update frequency, cache/fallback use) | Data team | Automatic acceptance or rejection of stale rates |
| Formal confirmation that provider ids are stable | Data team | Long-term storage keyed on `provider_id` |
| Priority 3 provider mapping | Data team | Joining Priority 3 records to canonical pricing |
