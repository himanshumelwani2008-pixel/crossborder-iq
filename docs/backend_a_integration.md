# Backend A integration

This page states the current pricing, FX and quote rules for the API and overrides
older text elsewhere. The function reference in
[backend_c_integration.md](backend_c_integration.md) still applies.

## Currency policy (Backend A owns it)

**No currency has explicit written Data-team pricing approval.** Historical synthetic
payments that match the calculation show the arithmetic is consistent; they are not
approval.

| Currency | `pricing_approval(currency)` | Pricing | `POST /quotes` |
|---|---|---|---|
| USD, JPY | `project_supported_unconfirmed` | enabled: existing project-supported behaviour | quoted, `confirmed: false` |
| EUR | `project_supported_unconfirmed` | enabled, but needs an approved EUR rate with the snapshot's observation date | 503 `FX_RATE_UNAVAILABLE` with the current file (no `EUR_INR`) |
| GBP, SGD | `pending_data_confirmation` | disabled until explicit Data confirmation | 503 `PRICING_NOT_APPROVED` |
| AED, AUD, CAD | `pending_written_approval` | disabled until explicit written Data approval | 503 `PRICING_NOT_APPROVED` |

There is deliberately no "approved" value, so nothing can present a quote as
Data-approved. `quote_invoice_routes` applies the same policy and sets
`RouteQuotes.pricing_approval` on every result, so direct library callers get the same
answer as the API. The API keeps no currency list of its own: `app/services/quotes.py`
checks Backend A's `PRICING_ENABLED_CURRENCIES` before reading any rate and then calls
`quote_invoice_routes`. The former `CBIQ_DEMO_MODE` switch and `CONFIRMATION_PENDING`
code are removed. Enabling a currency is a change to Backend A's constants after
explicit Data-team confirmation.

## FX snapshot

`backend/fx_snapshot.py` reads `12_live_data/fx_latest.json` (or `CBIQ_FX_RATES_FILE`):
INR per 1 unit of foreign currency, `status: live` only, ECB source, every rate with the
snapshot's `as_of` date, no cached or fallback values, no AED, values parsed as `Decimal`.

**Freshness: no policy is established.** The Data team has not set a maximum FX age or
update frequency, so none is applied. Responses carry `fx.as_of` and
`fx.freshness_policy: "not_established"` with `stale_after: null`; show the date and do
not call the rates fresh. Once a project or Data decision supplies a limit, set
`CBIQ_FX_MAX_AGE_HOURS` (whole hours); older snapshots are then refused with
`FX_RATE_STALE`. There is no default value. The earlier fixed age rule was never a Data
rule and has been removed.

## Errors

| HTTP | Code |
|---|---|
| 422 | `INVALID_REQUEST`, `UNSUPPORTED_CURRENCY` |
| 503 | `PRICING_NOT_APPROVED`, `FX_RATE_UNAVAILABLE`, `FX_RATE_STALE` (only with a configured limit), `FX_SNAPSHOT_INVALID`, `PRICING_UNAVAILABLE`, `CONFIGURATION_INVALID` |

Errors are `{"error": {"code", "message"}}`. The examples below were produced by
running the code with invented test rates.

### Quote (saved)

```http
POST /quotes
{"invoice_id": "INV-DOC", "amount": "1000.00", "currency": "USD"}
```

`200` (one of the four provider quotes shown):

```json
{
 "invoice_id": "INV-DOC",
 "amount": "1000.00",
 "currency": "USD",
 "fx": {
  "usd_inr_rate": "83",
  "invoice_inr_rate": "83",
  "as_of": "2026-12-28",
  "retrieved_at": "2026-12-28T10:00:00+00:00",
  "freshness_policy": "not_established",
  "stale_after": null,
  "source": "European Central Bank (invented test values)",
  "rate_type": "test"
 },
 "gst_rate_on_fees": "0.18",
 "quotes": [
  {
   "rank": 1,
   "provider_id": "PROV_B",
   "provider_name": "Provider B",
   "fx_markup_cost_inr": "1162.00",
   "fixed_fee_inr": "0.00",
   "percentage_fee_inr": "0.00",
   "intermediary_fee_inr": "0.00",
   "tax_amount_inr": "0.00",
   "total_fee_cost_inr": "0.00",
   "total_additional_cost_inr": "1162.00",
   "total_rupee_outlay": "84162.00",
   "true_cost_percentage": "1.4000"
  },
  "… three more providers, same fields …"
 ],
 "cheapest_provider_id": "PROV_B",
 "most_expensive_provider_id": "BANK",
 "data_is_synthetic": true,
 "pricing_approval": "project_supported_unconfirmed",
 "confirmed": false,
 "quote_id": "QTE-BF8CF3A2AF714E6EAF4188A92F52279E",
 "created_at": "2026-12-31T21:48:39.890503+00:00",
 "expires_at": "2026-12-31T22:03:39.890503+00:00",
 "quote_digest": "62e0e7570d64d926a8a15431cbb5f254d42bbbf8522a5796812584cf0e8263f8"
}
```

### Disabled currency

```json
{
 "error": {
  "code": "PRICING_NOT_APPROVED",
  "message": "AUD provider pricing is not approved: converting the USD fixed and intermediary fees into AUD awaits written Data-team approval. No fees or quotes are produced."
 }
}
```

### EUR without a matching rate

```json
{
 "error": {
  "code": "FX_RATE_UNAVAILABLE",
  "message": "EUR/INR rate is missing (INR per 1 EUR); no rate is assumed."
 }
}
```

## Quote locking

Every `POST /quotes` response is saved unchanged (`app/services/quote_store.py`) with
`quote_id`, `created_at`, `expires_at` and `quote_digest` (SHA-256 of the saved record).
`POST /payments` must name the quote and repeat its invoice:

```http
POST /payments
{"quote_id": "QTE-BF8CF3A2AF714E6EAF4188A92F52279E",
 "quote_digest": "62e0e7570d64d926a8a15431cbb5f254d42bbbf8522a5796812584cf0e8263f8",
 "invoice_id": "INV-DOC", "amount": "1000.00", "currency": "USD", "provider_id": "PROV_B",
 "supplier_id": "SUP-DOC", "supplier_name": "Invented Supplier"}
```

The payment is built from the saved quote: amount, rate, fees and totals are copied, and
nothing is priced again (here `total_debit_inr` is `84162.00`, Provider B's
`total_rupee_outlay` in the quote, and the payment carries `quote_id`).

| Refusal | HTTP, code |
|---|---|
| Unknown quote | 404 `QUOTE_NOT_FOUND` |
| Saved record changed since issue (digest check) | 409 `QUOTE_INTEGRITY_FAILED` |
| `quote_digest`, invoice ID, amount or currency differ from the quote | 409 `QUOTE_MISMATCH` |
| Past `expires_at` | 409 `QUOTE_EXPIRED` |
| Currency no longer priced by Backend A | 409 `QUOTE_UNAVAILABLE` |
| Provider not in the quote | 422 `UNKNOWN_PROVIDER` |
| Quote already used for a payment | 409 `QUOTE_ALREADY_USED` |

**Limits, stated plainly.** The validity window is a prototype placeholder: 15 minutes,
configurable with `CBIQ_QUOTE_TTL_SECONDS`; it is not a business, Data or regulatory rule.
The digest detects a changed record but is not a signature. A saved quote is a synthetic
estimate, not a promise of what a payment would cost. No money moves.

## Arrival estimator

`backend/arrival_estimator.py` is a library only; no endpoint exposes it, and no project
or Data requirement for one was found.
