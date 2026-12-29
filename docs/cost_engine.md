# Cost Engine – Backend A, Module 1

> **Prototype notice.** CrossBorder IQ is a hackathon prototype. It does **not**
> move real money. "Bank Wire", "Provider A", "Provider B" and "Provider C" are
> **fictional** routes, and every fee in this document is a made-up example,
> not real-world pricing.

Code: `backend/cost_models.py`, `backend/cost_engine.py`
Tests: `tests/test_cost_engine.py`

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
provider prices and fetches no exchange rates.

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
`mid_market_rate`, and the nine calculated fields in the table in section 8.
All numbers are `Decimal`. All model objects are frozen (read-only).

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
| Negative fee | `Bank Wire: fixed_fee cannot be negative` |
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

## 15. Worked example: USD 12,000 at ₹83, 18% tax

Invoice value `A × r = 12,000 × 83 = ₹996,000`.

| Provider | FX markup | Fees before tax | Tax (18%) | **Total cost** | True cost % | Total outlay |
|---|---:|---:|---:|---:|---:|---:|
| Bank Wire | 11,952.00 | 4,316.00 | 776.88 | **17,044.88** | 1.7113 | 1,013,044.88 |
| Provider A | 996.00 | 10,126.00 | 1,822.68 | **12,944.68** | 1.2997 | 1,008,944.68 |
| Provider B | 1,992.00 | 6,308.00 | 1,135.44 | **9,435.44** | 0.9473 | 1,005,435.44 |
| Provider C | 5,976.00 | 3,818.00 | 687.24 | **10,481.24** | 1.0523 | 1,006,481.24 |

Bank Wire step by step: FX `12,000 × 83 × 0.012 = 11,952`. Fees before tax
`83 × (15 + 25 + 0.001 × 12,000) = 83 × 52 = 4,316`. Tax `0.18 × 4,316 = 776.88`.
Total `11,952 + 4,316 + 776.88 = 17,044.88`.

**Ranking:** Provider B → Provider C → Provider A → Bank Wire.
Provider B's large flat fee (USD 70) is small next to a big invoice, and its
markup and percentage fee are low.

## 16. Worked example: USD 500 at ₹83, 18% tax

Invoice value `500 × 83 = ₹41,500`.

| Provider | FX markup | Fees before tax | Tax (18%) | **Total cost** | True cost % | Total outlay |
|---|---:|---:|---:|---:|---:|---:|
| Bank Wire | 498.00 | 3,361.50 | 605.07 | **4,464.57** | 10.7580 | 45,964.57 |
| Provider A | 41.50 | 581.00 | 104.58 | **727.08** | 1.7520 | 42,227.08 |
| Provider B | 83.00 | 5,830.75 | 1,049.54 | **6,963.29** | 16.7790 | 48,463.29 |
| Provider C | 249.00 | 954.50 | 171.81 | **1,375.31** | 3.3140 | 42,875.31 |

Provider B's exact total is ₹6,963.285, which `ROUND_HALF_UP` rounds to
₹6,963.29. (Python's default "banker's rounding" would give 6,963.28.)

**Ranking:** Provider A → Provider C → Bank Wire → Provider B.
The order is almost reversed. On a small invoice, Provider B's USD 70 flat
fee becomes the biggest cost, and Provider A's tiny fixed fee wins. **The
best route depends on the invoice size**, which is why the engine
calculates rather than assuming.

## 17. Limitations and assumptions

- **Synthetic data only.** Provider names and fees are fictional.
- **Same-currency fees.** `F` and `I` must be in the invoice currency.
  Fees in another currency (for example a USD fee on a EUR invoice) are
  rejected rather than converted.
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
