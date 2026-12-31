# Data contract

## Pricing: `07_synthetic_demo_data/providers.json`
Provider IDs `BANK`, `PROV_A`, `PROV_B`, `PROV_C` are permanent; `name` is display text only.
Priority 3 uses the same ID strings but its fees differ from this file. Equivalence is **not
confirmed**, so Priority 3 payments are never repriced and get no provider name.

## FX: `12_live_data/fx_latest.json`
| Rule | Failure |
|---|---|
| `base` is `INR`; `quote_convention` is `INR per 1 unit of foreign currency` | `FX_SNAPSHOT_INVALID` |
| top-level `status` is `live` (cached and fallback refused); source is ECB | `FX_SNAPSHOT_INVALID` |
| maximum age of `as_of`: **no policy established** by Data or the project, so not checked; responses say `freshness_policy: not_established`. Only if `CBIQ_FX_MAX_AGE_HOURS` is set | `FX_RATE_STALE` |
| each rate used has the same `as_of` and status `live` | `FX_RATE_UNAVAILABLE` |
| AED has no approved source; an AED entry is ignored (AED pricing is also disabled, so AED gets `PRICING_NOT_APPROVED` first) | `PRICING_NOT_APPROVED` |
| values parsed as `Decimal`, never `float` | |

`retrieved_at` in quote metadata is read from `retrieved_at`, or `fetched_at`, which is
the field name the current file uses. Data should confirm which name is canonical.

## Priority 3: four CSVs in `10_priority3_synthetic_data`
payments, invoices, bank_statement, supplier_master. Loading stops with a named file, row
and field if a rule is broken. Naive `sent_at_ist` times are IST. Amounts are used as given.

## Payment record (served by C)
IDs are strings. Money is a decimal string. Unknown values are `null`, never zero.
`total_debit_inr` is a synthetic estimate, not a bank debit; `expected_debit_inr` is a
deprecated alias with the same value. `credited_date` comes only from source data.
`beneficiary_account` appears only with a valid `X-Internal-Key`.
