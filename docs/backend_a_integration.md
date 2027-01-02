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

`amount` is a decimal string of **ASCII digits** (`^[0-9]{1,13}(\.[0-9]{1,8})?$`).
Digits of other scripts, such as full-width `"１０００"` or Arabic-Indic `"١٠٠٠"`, are
`422 INVALID_REQUEST` (before 2027-01-02 they were read as 1000 and priced).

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

## Arrival estimator: `GET /arrival-estimates`

The frontend's arrival screen needs it, so the library is exposed read-only (nothing is saved):

```http
GET /arrival-estimates?currency=USD&initiated_at=2026-01-07T10:00:00%2B05:30
```

| Input | Rule |
|---|---|
| `currency` | required, `^[A-Z]{3}$`, one of the 8 supported currencies (arrival does not depend on pricing approval) |
| `initiated_at` | optional ISO 8601 **with offset**, ASCII digits only; default now |

**Inputs, all synthetic:**
- Providers and cut-offs come from `providers.json` (`cutoff_ist`, in `Asia/Kolkata`).
- History comes from credited rows of `07_synthetic_demo_data/payments.csv` (or `CBIQ_ARRIVAL_HISTORY_FILE`). The corridor is `INR-<currency>`.
- Business days are Monday to Friday. **No holidays are configured**, because no holiday data exists for these providers; each response says so in `calendar_note`. All 500 demo rows agree with that calendar.

**Results.** Each provider gets a `status`:
- `estimated`: P10 / P50 / P90 of its recorded settlement times (nearest rank).
- `insufficient_data`: no dates.
- `error`: no dates.

`guaranteed` is always `false`. The advertised `settle_min_days` / `settle_max_days` are **not** used to invent dates.

**Errors:** 422 `INVALID_REQUEST` or `UNSUPPORTED_CURRENCY`; 503 `ARRIVAL_DATA_UNAVAILABLE` (history or provider file missing or unreadable), in the usual `{"error": {code, message}}` envelope.

Tests: `tests/test_backend_a_arrivals.py` (24), including parity with a direct library call.

## Main application integration (Backend A)

`app/main.py` builds the application with `create_app()`; `app` is created from it, so
`uvicorn app.main:app` is unchanged. Backend A owns this wiring and
`app/integration/`. It does not own Backend B's risk rules or Backend C's payment,
reconciliation or Priority 3 logic, and none of that is copied here.

### Backend B's risk routes in the main application (optional)

| `CBIQ_RISK_ROUTES` | Result |
|---|---|
| unset or empty (**default**) | Not mounted. The main application is exactly as before; run Backend B as its own service (`uvicorn --factory backend.risk_api:create_app`). |
| `mounted` | Backend B's own router (`backend.risk_api.build_router`) is included unchanged. |
| anything else | Startup is refused (`RiskMountError`). |

When mounted, the six routes are exactly Backend B's:

| Method | Path |
|---|---|
| POST | `/risk/assessments` |
| GET | `/risk/assessments/{assessment_id}` |
| GET | `/risk/assessments/{assessment_id}/explanation` |
| GET | `/risk/payments/{payment_id}/assessments` |
| GET | `/risk/invoices/{invoice_id}/assessments` |
| GET | `/risk/suppliers/{supplier_id}/assessments` |

Mounting needs `CBIQ_INTERNAL_API_KEY` (startup is refused without it) and
`CBIQ_DATA_DIR`, plus optional `CBIQ_DATA_PREFIX` (Backend B's reference data, as for its
own service). No other route changes, and none collides.

**Access.** Every mounted `/risk` route requires the header `X-Internal-Key` equal to
`CBIQ_INTERNAL_API_KEY`. A missing or wrong key is `401 {"detail": "A valid
X-Internal-Key header is required."}`, checked before the request body. This reuses the
project's existing service key. **It is a prototype gate for synthetic data, not
production authentication**: there are no users, roles, key rotation or audit log. Do
not expose the mounted routes publicly.

**Error bodies.** Mounted routes keep Backend B's own bodies (`{"detail": ...}`), including
its 422 validation body, exactly as its standalone service sends them. Tests compare the
two. All other routes keep `{"error": {"code", "message"}}`. Unifying the two formats is
a Backend B decision.

**Payment and reconciliation adapters** (`app/integration/risk.py`) give Backend B, in
process, exactly what Backend C's HTTP API serves it:

| Adapter | Equivalent HTTP call | Unknown | Data not loaded or unreadable |
|---|---|---|---|
| `CatalogPaymentService` | `GET /payments/{id}` and the paged `GET /payments`, with the internal key (accounts included) | `None` (Backend B: 404) | `PaymentServiceUnavailable` (Backend B: 503) |
| `CatalogReconciliationSource` | Backend C's own `GET /payments/{id}/reconciliation` handler | `None`: not reconciled, never confirmed | `PaymentServiceUnavailable` |

Backend B's own parsers (`payment_from_mapping`, `from_view`) read the result. A view that
cannot be trusted (wrong payment, wrong result group, missing fields, a problem code that
is not text) is `InvalidPaymentResponse`; Backend B then reports reconciliation as
unavailable and not checked. Nothing is repaired or guessed. Problem codes are passed on
unchanged, **including codes Backend A does not know**. Tests check that the adapters
return the same objects as Backend B's HTTP clients, on the integration baseline and on
Backend C's `backend-c/remediation` branch.

### Browser access (CORS) and OpenAPI

`app/integration/cors.py`: with `CBIQ_CORS_ORIGINS` set, listed origins may call the API from a
browser. The rules:
* methods `GET` and `POST`;
* only `Content-Type` among request headers, so `X-Internal-Key` can never come from a browser;
* no credentials;
* `*` is refused.

Unset means unchanged behaviour: no CORS headers. Tests: `tests/test_backend_a_cors.py`.

`create_app()` corrects the generated OpenAPI in three ways (documentation only; replies are
unchanged):
* main-application 422 replies are described as the `{"error": ...}` body the handler really
  sends;
* mounted risk routes declare the `InternalKey` security scheme, 401, and Backend B's
  404/502/503;
* the 422 wording is fixed so the document is identical on Python 3.11 and 3.13.

`scripts/export_openapi.py` writes `docs/openapi/`, and `tests/test_frontend_contract.py`
fails on drift. Frontend guide: [frontend_backend_integration.md](frontend_backend_integration.md).

### Backend C interfaces

| Item | Status (verified 2027-01-02) |
|---|---|
| `POST /payments`, Priority 3 invoice checks (D8) | On `backend-c/remediation` (`b9eae08`), **not yet on the integration branch**. Observed replies, all in `{"error": {"code", "message"}}`: 503 `DATA_UNAVAILABLE`, 422 `UNKNOWN_INVOICE`, 409 `SUPPLIER_MISMATCH`, 409 `INVOICE_CURRENCY_MISMATCH`, 409 `INVOICE_AMOUNT_MISMATCH`, 409 `DUPLICATE_PAYMENT`, and also 503 `DATA_ERROR` (unreadable Priority 3 files), which is not in the agreed list. Clients should treat any 503 as "try later" and any unknown code by its HTTP status. |
| `LINE_ALREADY_USED`, `POSSIBLE_REPEAT_UPLOAD` | Produced by Backend C's real code on `b9eae08` and passed through unchanged. Backend B treats both as "under review" (reconciliation not checked, approved floor): **neither alone is scored as a duplicate**. |
| D7 `POST /payments/{payment_id}/reconciliation/resolutions` | **Not implemented** anywhere (not on `b9eae08`). No schema, authentication or error codes exist, so Backend A has built nothing for it. Agreed direction: Backend A forwards and authorises callers; Backend C validates and stores. When Backend C publishes the contract, Backend A adds one route beside the existing ones, behind the same access check. |
| Statement upload (`POST /reconciliation-runs`, `POST /reconcile`) | **No access control** on either branch. Anyone who can reach the server can upload a statement. Acceptable only for this local synthetic prototype. The authorisation context (who may upload, for which payments) is not agreed, so Backend A has added no mechanism. |

**Transaction identity.** `payment_id` and `bank_line_id` are dataset-local. No real bank
transaction ID or paying-account identifier exists in the shared data. Backend A treats
neither ID as a bank identity, adds no identity fields and does no identity matching. It
passes Backend C's evidence on unchanged; Backend C sends uncertain cases to review.

### Service configuration

| Variable | Behaviour (verified by `tests/test_backend_a_service_config.py`) |
|---|---|
| `CBIQ_BACKEND_C_URL` unset | Backend B's standalone service runs in **offline CSV mode** (documented Backend B behaviour). |
| set without `http://` or `https://` | Backend B's service refuses to start. |
| trailing slashes | Removed; a path prefix such as `http://host/api/` is kept. |
| timeout | 5 seconds per request (Backend B's default; not configurable). |
| unreachable, timeout or HTTP error | `503`, "No assessment was made". **No fallback to CSV** when a URL is set. |
| no reconciliation, or an unreadable one | Reconciliation "not checked"; never a confirmation. |

In mounted mode `CBIQ_BACKEND_C_URL` is not used: Backend B reads Backend C in process.
`.env.example` lists every variable with no secrets.
