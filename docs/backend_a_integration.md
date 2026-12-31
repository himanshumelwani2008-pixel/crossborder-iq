# Backend A integration

This page is current and overrides `backend_c_integration.md` where they differ.

| Currency | `pricing_approval` | `POST /quotes` |
|---|---|---|
| AUD, CAD | `data_approved_synthetic` | quoted |
| AED | `data_approved_synthetic` | 503 `FX_RATE_UNAVAILABLE` (no approved source) |
| USD, EUR, JPY | `unconfirmed` | 503 `CONFIRMATION_PENDING`; quoted with `confirmed: false` only if `CBIQ_DEMO_MODE=1` |
| GBP, SGD | `not_approved` | 503 `PRICING_NOT_APPROVED`, also in demo mode |

EUR also needs a same-date EUR rate, which the current file lacks.

`quote_invoice_routes(invoice, rates)` keeps its signature. It reports what can be
*calculated*; the confirmation gate is applied by the API layer (`app/services/quotes.py`),
so a direct library caller must check `pricing_approval(currency)` itself.

| HTTP | Code |
|---|---|
| 422 | `INVALID_REQUEST`, `UNSUPPORTED_CURRENCY` |
| 503 | `PRICING_NOT_APPROVED`, `CONFIRMATION_PENDING`, `FX_RATE_UNAVAILABLE`, `FX_RATE_STALE`, `FX_SNAPSHOT_INVALID`, `PRICING_UNAVAILABLE` |

Errors are `{"error": {"code", "message"}}`. Examples were produced by running the code with invented test values.

### Quote

```http
POST /quotes
{
 "invoice_id": "INV-DOC",
 "amount": "1000.00",
 "currency": "AUD"
}
```

`200`

```json
{
 "invoice_id": "INV-DOC",
 "amount": "1000.00",
 "currency": "AUD",
 "fx": {
  "usd_inr_rate": "83",
  "invoice_inr_rate": "55",
  "as_of": "2026-12-31",
  "retrieved_at": "2026-12-31T10:00:00+00:00",
  "stale_after": "2027-01-03T00:00:00+00:00",
  "source": "European Central Bank (invented test values)",
  "rate_type": "test"
 },
 "gst_rate_on_fees": "0.18",
 "quotes": [
  {
   "rank": 1,
   "provider_id": "PROV_B",
   "provider_name": "Provider B",
   "fx_markup_cost_inr": "770.00",
   "fixed_fee_inr": "0.00",
   "percentage_fee_inr": "0.00",
   "intermediary_fee_inr": "0.00",
   "tax_amount_inr": "0.00",
   "total_fee_cost_inr": "0.00",
   "total_additional_cost_inr": "770.00",
   "total_rupee_outlay": "55770.00",
   "true_cost_percentage": "1.4000"
  },
  "\u2026 three more, same shape"
 ],
 "cheapest_provider_id": "PROV_B",
 "most_expensive_provider_id": "BANK",
 "data_is_synthetic": true,
 "pricing_approval": "data_approved_synthetic",
 "confirmed": true
}
```

### Unconfirmed currency

```http
POST /quotes
{
 "invoice_id": "INV-DOC",
 "amount": "1000.00",
 "currency": "USD"
}
```

`503`

```json
{
 "error": {
  "code": "CONFIRMATION_PENDING",
  "message": "USD provider pricing has no Data-team approval yet."
 }
}
```

The arrival estimator (`backend/arrival_estimator.py`) is a library only; no endpoint exposes it.
