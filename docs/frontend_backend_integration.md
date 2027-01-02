# Frontend ↔ backend integration guide

For a separate frontend that calls the CrossBorder IQ backend. Everything here was checked
against the code on branch `backend/completion`; §18, §20 and §21 were updated on
`fullstack/completion`. Examples are real replies produced with
**synthetic data and invented FX rates** (`scripts/` and the tests show how). Nothing here
is a real bank, provider, price or rate.

The machine-readable contract is in [`docs/openapi/`](openapi/):

| File | When |
|---|---|
| `crossborder-iq.json` | default server |
| `crossborder-iq-with-risk.json` | server started with `CBIQ_RISK_ROUTES=mounted` |

Both are OpenAPI 3.1. `tests/test_frontend_contract.py` fails if they differ from the code,
so they can be used to generate a typed client. A running server also serves them at
`/openapi.json`, with interactive pages at `/docs`.

## 1. Start the backend

```bash
python -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/uvicorn app.main:app --port 8000
```

Check it: `GET http://127.0.0.1:8000/health` → `200 {"status": "ok"}`.

With the risk routes in the same server (needs Backend B's reference data):

```bash
export CBIQ_RISK_ROUTES=mounted
export CBIQ_INTERNAL_API_KEY=choose-a-local-value   # server only; never in the frontend
export CBIQ_DATA_DIR=crossborder-iq-data/10_priority3_synthetic_data
export CBIQ_DATA_PREFIX=priority3_
.venv/bin/uvicorn app.main:app --port 8000
```

Run **one worker** when the risk routes are mounted. Risk history is kept in memory per
process (section 16).

## 2. Base URL

There is no path prefix: routes start at the server root (`/quotes`, `/payments`, ...).
The frontend needs one setting, the backend's base URL, for example:

```
VITE_CBIQ_API_BASE_URL=http://127.0.0.1:8000   # or the framework's equivalent
```

Nothing else the frontend needs is secret. Never put `CBIQ_INTERNAL_API_KEY`, database
paths or any other server variable in frontend configuration.

## 3. Authentication: there is none for users

| Who | How | Status |
|---|---|---|
| End users | — | **Not implemented.** The project has no user accounts, login, roles or tenants. Every main-application route answers anyone who can reach the server. |
| Service to service | `X-Internal-Key: <CBIQ_INTERNAL_API_KEY>` | Prototype shared key. It shows beneficiary accounts on `GET /payments*`, and is **required** on every mounted `/risk` route (401 without it). |

Consequences for a browser frontend:

* **Do not send `X-Internal-Key` from a browser.** CORS refuses it (section 4). Anyone
  who reads the key from the page would get full risk access and see accounts.
* **The `/risk` routes cannot be called directly from a browser.** Use a server-side
  component you control (a "backend for frontend") that holds the key and forwards the
  request, or wait for a user authentication design (see the dependency register).
* **Deploy only locally or on a private network** until authentication exists.

## 4. CORS (browser access)

Off by default. To let a frontend on another origin call the API:

```bash
export CBIQ_CORS_ORIGINS=http://localhost:5173              # development
export CBIQ_CORS_ORIGINS=http://localhost:5173,https://<your-frontend-host>   # several
```

| Rule | Value |
|---|---|
| Origins | exact `scheme://host[:port]` list; `*`, paths and malformed values stop startup |
| Methods | `GET`, `POST` |
| Request headers | `Content-Type` (plus the CORS-safelisted `Accept`, `Accept-Language`, `Content-Language`) |
| Credentials | not allowed (no cookies) |
| Preflight cache | 600 s |

There is no built-in production origin: each deployment sets its own. Example preflight
reply for `http://localhost:5173`:

```
200  access-control-allow-origin: http://localhost:5173
     access-control-allow-methods: GET, POST
     access-control-allow-headers: Accept, Accept-Language, Content-Language, Content-Type
     access-control-max-age: 600
```

Error replies (4xx/5xx) carry the same header, so the frontend can read them.

## 5. Endpoint inventory

"Owner" is the team that owns the business logic. "Key" means `X-Internal-Key`.

| Method | Path | Purpose | Owner | Key | Success |
|---|---|---|---|---|---|
| GET | `/health` | server is up | A | no | 200 |
| POST | `/quotes` | price an invoice with every provider; saves the quote | A | no | 200 |
| POST | `/payments` | record a payment from a saved quote | C (quote check: A) | no | 201 |
| GET | `/payments` | list payments (`limit` 1–200, `offset`, filters in OpenAPI) | C | optional (adds accounts) | 200 |
| GET | `/payments/{payment_id}` | one payment with status history | C | optional (adds account) | 200 |
| GET | `/payments/{payment_id}/status` | status and history | C | no | 200 |
| POST | `/payments/{payment_id}/status` | move to the next status | C | no | 200 |
| POST | `/reconciliation-runs` | upload a bank statement (JSON) and save the run | C | no | 201 |
| GET | `/reconciliation-runs/{run_id}` | a saved run | C | no | 200 |
| GET | `/payments/{payment_id}/reconciliation` | the payment's standing reconciliation evidence | C | no | 200 |
| POST | `/reconcile` | dry-run matching; nothing saved | C | no | 200 |
| POST | `/risk/assessments` | assess a payment (only when mounted) | B | **yes** | 201 |
| GET | `/risk/assessments/{assessment_id}` | one assessment | B | **yes** | 200 |
| GET | `/risk/assessments/{assessment_id}/explanation` | its explanation | B | **yes** | 200 |
| GET | `/risk/payments/{payment_id}/assessments` | history for a payment | B | **yes** | 200 |
| GET | `/risk/invoices/{invoice_id}/assessments` | history for an invoice | B | **yes** | 200 |
| GET | `/risk/suppliers/{supplier_id}/assessments` | history for a supplier | B | **yes** | 200 |

**Not available:**
* an arrival-date endpoint (the Arrival Estimator is a library only);
* a file-upload endpoint (statements are JSON);
* the conflict-resolution endpoint `POST /payments/{payment_id}/reconciliation/resolutions`;
* releasing held payments.

Don't build screens that depend on them.

## 6–8. Requests, replies and errors

### Error bodies

| Routes | Body |
|---|---|
| all main-application routes | `{"error": {"code": "<CODE>", "message": "<text>"}}` |
| mounted `/risk` routes (Backend B's format) | `{"detail": "<text>"}`, or for field validation `{"detail": [{"loc": [...], "msg": "...", "type": "..."}]}` |

Branch on the HTTP status and `error.code`. Show `message` as text: it is not stable and
is not for parsing. Treat an unknown `code` by its HTTP status.

| HTTP | Meaning for the UI | Codes (main application) |
|---|---|---|
| 200 / 201 | done (check the body for review states, section 9) | — |
| 401 | missing or wrong service key (risk routes only) | `{"detail": ...}` |
| 404 | not found | `NOT_FOUND` |
| 409 | conflict with saved state: do not retry unchanged | `DUPLICATE_PAYMENT`, `QUOTE_EXPIRED`, `QUOTE_MISMATCH`, `QUOTE_UNAVAILABLE`, `TRANSITION_NOT_ALLOWED`, `READ_ONLY_PAYMENT`, `SUPPLIER_MISMATCH`, `INVOICE_CURRENCY_MISMATCH`, `INVOICE_AMOUNT_MISMATCH` |
| 422 | the request is wrong: show and let the user fix it | `INVALID_REQUEST`, `UNSUPPORTED_CURRENCY`, `UNKNOWN_PROVIDER`, `UNKNOWN_INVOICE`, `REASON_REQUIRED` |
| 502 | risk: Backend C sent data that could not be read; no assessment | `{"detail": ...}` |
| 503 | a dependency or data is unavailable: show "unavailable", allow a later retry | `PRICING_NOT_APPROVED`, `FX_RATE_UNAVAILABLE`, `FX_RATE_STALE`, `FX_SNAPSHOT_INVALID`, `PRICING_UNAVAILABLE`, `CONFIGURATION_INVALID`, `DATA_UNAVAILABLE`, `DATA_ERROR` |
| 500 | server fault | plain text from the server |

`INVALID_REQUEST` messages list field names only, never the values sent.

## 9. Statuses the UI must keep apart

Never collapse these into "success".

| Where | Field | Values and meaning |
|---|---|---|
| Payment | `status` | `CREATED` → `INITIATED` → `PROCESSING` → `COMPLETED`; `FAILED` from CREATED/INITIATED/PROCESSING; `RETURNED` from PROCESSING/COMPLETED. FAILED and RETURNED need `reason`. Anything else is `409 TRANSITION_NOT_ALLOWED`. |
| Reconciliation line | `result` | `matched` (confirmed), `needs_review` (a person must look), `unmatched_payment`, `unmatched_bank_transaction` |
| Payment reconciliation view | `confirmed` / `candidates` / `unmatched` | A payment is confirmed only when `confirmed` is non-empty **and** `candidates` is empty. `reconciliation: null` means "not reconciled yet", not "failed". |
| Problem codes | `problems[].code` | 15 values in OpenAPI (`Problem`). `REFERENCE_DUPLICATE`, `LINE_ALREADY_USED` and `POSSIBLE_REPEAT_UPLOAD` mean **review**. The last two do **not** prove a duplicate payment. |
| Risk assessment | `assessment_status` | `COMPLETED`, or `INCOMPLETE` when a check did not run (see `checks_not_run`) |
| | `risk_level` | `LOW`, `MEDIUM`, `HIGH`, `CRITICAL` |
| | `recommendation` | `CONTINUE_STANDARD_CHECKS`, `REVIEW_REQUIRED`, `MANUAL_REVIEW_BEFORE_PAYMENT`. Advice only: nothing approves or sends money. |
| | `data_confidence` | `HIGH`, `MEDIUM`, `LOW` |
| | `risk_factors[].severity` | `LOW`, `MEDIUM`, `HIGH`, `UNKNOWN` (check could not run) |
| Quote | `pricing_approval` | `project_supported_unconfirmed` for every priced currency; `confirmed` is always `false`. Show "unconfirmed synthetic pricing". |

The risk values are plain strings in OpenAPI. The lists above come from Backend B's enums
(`backend/risk_models.py`), and the contract tests check replies against them.

## 10. Money and currency

* **Every amount is a decimal string** (`"84162.00"`, `"1.4000"`), never a JSON number.
  Keep it as a string or a decimal type. Do not parse it into a float for arithmetic.
* Send amounts as strings with ASCII digits only, at most 13 digits and 8 decimals
  (`"1000.00"`). `"１０００"`, `"1e3"`, `"1,000"` and numbers are `422 INVALID_REQUEST`.
* INR fields end in `_inr`. `true_cost_percentage` is a percentage with 4 decimals.
* Quotes may echo very small amounts in exponent form (`"0.00000001"` → `"1E-8"`): display
  with a decimal formatter.

**Currencies for `POST /quotes`:**

| Currency | Reply |
|---|---|
| USD, JPY | quoted |
| EUR | quoted only when the FX snapshot has an approved EUR rate for its date; with the current repository snapshot: `503 FX_RATE_UNAVAILABLE` |
| GBP, SGD | `503 PRICING_NOT_APPROVED` (awaiting Data confirmation) |
| AED, AUD, CAD | `503 PRICING_NOT_APPROVED` (awaiting written Data approval) |
| anything else | `422 UNSUPPORTED_CURRENCY` |

Providers: `BANK` (Bank wire), `PROV_A`, `PROV_B`, `PROV_C`. These are synthetic providers,
not real companies. Use `provider_id` as the key and `provider_name` for display.

## 11. Dates and times

* Datetimes are ISO 8601 with a zone (`2027-01-01T23:28:48.166084+00:00` or `...Z`).
  Store them as instants and show them in the user's zone.
* Dates (`value_date`, `statement_from`, `as_of`) are `YYYY-MM-DD` with no zone.
* Payment initiation days and reconciliation windows use **India time (UTC+05:30)**. A
  payment sent at 23:00 UTC counts as the next day in India.
* `fx.freshness_policy` is `not_established` and `stale_after` is `null`. Show `fx.as_of`.
  Do not label rates "live" or "fresh".

## 12. Quote flow

```http
POST /quotes
Content-Type: application/json

{"invoice_id": "INV-E1", "amount": "1000.00", "currency": "USD"}
```

`200` (one of four provider quotes shown):

```json
{"invoice_id": "INV-E1", "amount": "1000.00", "currency": "USD",
 "fx": {"usd_inr_rate": "83", "invoice_inr_rate": "83", "as_of": "2027-01-01",
        "retrieved_at": "2027-01-01T10:00:00+00:00", "freshness_policy": "not_established",
        "stale_after": null, "source": "European Central Bank (invented test values)", "rate_type": "test"},
 "gst_rate_on_fees": "0.18",
 "quotes": [{"rank": 1, "provider_id": "PROV_B", "provider_name": "Provider B",
   "fx_markup_cost_inr": "1162.00", "fixed_fee_inr": "0.00", "percentage_fee_inr": "0.00",
   "intermediary_fee_inr": "0.00", "tax_amount_inr": "0.00", "total_fee_cost_inr": "0.00",
   "total_additional_cost_inr": "1162.00", "total_rupee_outlay": "84162.00",
   "true_cost_percentage": "1.4000"}],
 "cheapest_provider_id": "PROV_B", "most_expensive_provider_id": "BANK",
 "data_is_synthetic": true, "pricing_approval": "project_supported_unconfirmed", "confirmed": false,
 "quote_id": "QTE-E4DC05E8FFBD4220BB5F62BFB53C78B5",
 "created_at": "2027-01-01T23:28:48.166084+00:00", "expires_at": "2027-01-01T23:43:48.166084+00:00",
 "quote_digest": "4ca452cc48a95b7b13ad6bcf4d926a2f5e67aee274bde1e80f910a01d5fe1a1e"}
```

`quotes` is sorted cheapest first. A quote can be used for one payment until `expires_at`
(15 minutes by default, a prototype setting). After that, get a new quote.

Then record the payment with the chosen provider:

```http
POST /payments
{"quote_id": "QTE-E4DC05E8FFBD4220BB5F62BFB53C78B5",
 "quote_digest": "4ca452cc48a95b7b13ad6bcf4d926a2f5e67aee274bde1e80f910a01d5fe1a1e",
 "invoice_id": "INV-E1", "supplier_id": "SUP-E", "supplier_name": "Invented Supplier",
 "amount": "1000.00", "currency": "USD", "provider_id": "PROV_B"}
```

The reply is `201`, a `Payment` with `payment_id`, `reference`, `status: "CREATED"` and the
expected INR debit. Errors:
* The invoice already has a live payment: `409 DUPLICATE_PAYMENT`.
* The quote changed or doesn't match: `409 QUOTE_MISMATCH`.
* The quote expired: `409 QUOTE_EXPIRED`.
* For Priority 3 invoices (`P3INV…`), when the server has that data: `422 UNKNOWN_INVOICE`,
  `409 SUPPLIER_MISMATCH`, `409 INVOICE_CURRENCY_MISMATCH` or `409 INVOICE_AMOUNT_MISMATCH`.
* For Priority 3 invoices when the data isn't loaded: `503 DATA_UNAVAILABLE`.
* For Priority 3 invoices when the data can't be read: `503 DATA_ERROR`.

**Note:** `GET /payments` also lists three legacy mock payments with IDs `"1"`, `"2"` and
`"3"` (`source_generation: "mock"`), whose amounts are null. Filter or label them.
`is_mock: true` marks synthetic records.

Move the status forward with `POST /payments/{payment_id}/status`, body
`{"status": "INITIATED"}`. `FAILED` and `RETURNED` also need `"reason"`.

## 13. Reconciliation flow

Statements are uploaded as **JSON**, at most 10,000 lines per request. There is no
multipart or CSV upload: parse the file in the frontend or in your server component.

```http
POST /reconciliation-runs
{"payment_source": "api", "transactions": [
  {"bank_line_id": "L1", "value_date": "2027-01-02", "debit_inr": "84162.00",
   "reference": "CBQ-F04D699258", "description": "OUTWARD REMITTANCE Invented Supplier"}]}
```

`payment_source` is `api` for payments made through this API. Use `priority3` and `mock`
only for those synthetic datasets. `201`:

```json
{"run_id": "RUN-CD3F23645E00439F", "created_at": "2027-01-01T23:28:48.262557Z",
 "rules_version": "c-rules-1.1", "payment_source": "api",
 "statement_from": "2027-01-02", "statement_to": "2027-01-02",
 "is_mock": true, "thresholds_are_provisional": true,
 "summary": {"matched": 1, "needs_review": 0, "unmatched_payment": 0, "unmatched_bank_transaction": 0},
 "results": [{"result": "matched", "method": "exact_reference",
   "explanation": "Reference is identical and debit is 0 days after initiation; amount equals the estimate",
   "bank_line_id": "L1", "payment_id": "PAY-BB3C6BA70B47", "candidate_payment_ids": [],
   "amount_difference_inr": "0.00", "days_after_initiation": 0, "name_score": 100, "problems": []}]}
```

Then read the payment's standing evidence with `GET /payments/{payment_id}/reconciliation`:

```json
{"payment_id": "PAY-BB3C6BA70B47",
 "reconciliation": {"run_id": "RUN-CD3F23645E00439F", "created_at": "2027-01-01T23:28:48.262557Z",
   "rules_version": "c-rules-1.1", "statement_from": "2027-01-02", "statement_to": "2027-01-02",
   "confirmed": [{"result": "matched", "method": "exact_reference", "bank_line_id": "L1", "...": "..."}],
   "unmatched": [], "candidates": []}}
```

**Current rules** (Backend C, provisional):
* A line is confirmed only when it carries the payment's reference, falls 0 to 5 days after
  initiation (India time), and its amount is within the larger of INR 1 or 0.1%.
* Everything else goes to review or stays unmatched.
* Re-sending the same statement keeps one confirmation.
* A second, different debit with the same reference sends both to review.

`bank_line_id` and `payment_id` are dataset-local identifiers, **not bank transaction IDs**.
Don't present them as bank references.

`POST /reconcile` takes the same body without `payment_source` and saves nothing. Use it
for previews only.

## 14–16. Risk assessment, explanation and history

Mounted only. Every call needs `X-Internal-Key`, so route these calls through your server
component (section 3).

```http
POST /risk/assessments
X-Internal-Key: <server-side secret>
{"payment_id": "PAY-BB3C6BA70B47"}
```

`documents` (list of strings, at most 50) and `stage` (`monitoring`, the default, or
`pre_payment`) are optional. `201` (one of three factors shown):

```json
{"assessment_id": "70eb4d0c-8480-4431-ac7d-94331f6a3f43", "payment_id": "PAY-BB3C6BA70B47",
 "invoice_id": "INV-E1", "supplier_id": "SUP-E", "risk_score": 65, "risk_level": "HIGH",
 "recommendation": "MANUAL_REVIEW_BEFORE_PAYMENT",
 "risk_factors": [{"code": "CURRENCY_MISMATCH", "category": "cross_record", "severity": "MEDIUM",
   "weight": 40, "points": 40, "reason": "Invoice currency AUD but payment currency USD.",
   "recommended_action": "Correct the payment or obtain a matching invoice.",
   "evidence": ["payment:PAY-BB3C6BA70B47", "invoice:INV-E1"]}],
 "risk_explanation": "Risk score 65/100 (HIGH). ... This is a rule-based review priority, not a fraud probability.",
 "assessment_status": "INCOMPLETE", "checks_not_run": ["documents", "duplicate_invoice", "amount", "beneficiary"],
 "data_quality_warnings": ["documents not checked: no document list was supplied.", "..."],
 "assessed_at": "2027-01-01T23:28:48.296450+00:00", "model_version": "rules-1.1.0",
 "data_confidence": "LOW", "insufficient_history": ["duplicate_invoice", "amount"],
 "settings_fingerprint": "…", "input_fingerprint": "…", "input_snapshot": "{…}"}
```

Show these fields:
* `checks_not_run` and `data_quality_warnings`, prominently. A check that did not run is
  not a pass.
* `risk_explanation`, which is a ready-made summary.
* `input_snapshot`, which is a JSON string. Parse it only if you need it.

Errors:

| Status | When | Body |
|---|---|---|
| 401 | no key | `{"detail": "A valid X-Internal-Key header is required."}` |
| 404 | unknown payment | `{"detail": "Payment NOPE was not found."}` |
| 503 | payment data unavailable | — |
| 502 | unreadable payment data | — |

When Backend C's reconciliation can't be read, the reply is still 201, but `reconciliation`
appears in `checks_not_run` with a warning. It is never shown as confirmed.

* **Explanation:** `GET /risk/assessments/{assessment_id}/explanation` returns only the
  explanation fields.
* **History:** `GET /risk/{payments|invoices|suppliers}/{id}/assessments` returns a list,
  oldest first (`[]` when none).

  Each `POST` adds a new assessment; nothing is overwritten and there is no idempotency key.
  **History is lost when the server restarts.**

## 17. Loading and unavailable services

* `503` from any route: show the service or data as unavailable, keep the user's input, and
  offer a retry. Never show cached or guessed values.
* A risk assessment with `assessment_status: "INCOMPLETE"` is a result: show it with its
  missing checks.
* Measured on a development container (synthetic data, one worker): quotes and payments
  take about 4 ms, risk assessments about 55 ms, and a 10,000-line statement up to about
  1 s. There is no agreed performance target, so show a loading state for uploads and
  assessments.

## 18. Retries and idempotency

Two routes take an optional `Idempotency-Key` header (1–100 of `A-Z a-z 0-9 . _ : -`).
Both are approved by their owners (Backend B, Backend C; coordinator, 2027-01-02).
A save under a key that another request already resolved is refused with `409`.

| Request | Retrying it |
|---|---|
| `POST /payments` | Safe: a retry of the same invoice returns `409 DUPLICATE_PAYMENT`, and each quote can be used once. After a network error, `GET /payments?invoice_id=…` shows whether it was created. |
| `POST /reconciliation-runs` | With a key: the same key and body return the saved run (`201`, `Idempotent-Replayed: true`); another body is `409 IDEMPOTENCY_KEY_REUSED`. Without a key: a new run each time (no second confirmation). |
| `POST /risk/assessments` | With a key: the same key and body return the saved assessment (`Idempotent-Replayed: true`); another body is `409` (`{"detail"}`). Without a key, or with a new key, a new assessment (an intentional reassessment). |
| `GET` routes | Safe to retry. |

The frontend sends one key per user action and reuses it only when it retries that action.

## 19. File upload requirements

There is no file endpoint. Statement lines are JSON objects:

| Field | Rules |
|---|---|
| `bank_line_id` | 1–100 chars, required |
| `value_date` | `YYYY-MM-DD` |
| `debit_inr` | decimal string |
| `reference` | ≤ 100 chars |
| `description` | ≤ 500 chars |
| `currency` | optional, default `INR`; any other value sends the line to review |

A request holds at most 10,000 lines. Invalid values are accepted and reported as line
problems (`DATE_INVALID`, `AMOUNT_INVALID`, `CURRENCY_NOT_INR`) rather than refusing the
whole upload. **Anyone who can reach the server can upload**: there is no upload
authorisation yet.

## 20. Known limitations and external dependencies

See `BACKEND_DEPENDENCY_REGISTER.md` for owners and decisions. In short:
* no user authentication or authorisation;
* statement upload is open to anyone who can reach the server;
* risk history is durable only when `CBIQ_RISK_DB_PATH` is set (in memory otherwise);
* the resolutions endpoint and held-payment release don't exist (proposals in
  `docs/backend_c_decision_proposals.md`);
* Backend C's matching rules are provisional;
* currency approvals and the official Data package are pending;
* all data and prices are synthetic.

## 21. Added on `fullstack/completion`

| Route | Purpose | Owner | Notes |
|---|---|---|---|
| `GET /arrival-estimates?currency=USD&initiated_at=…` | P10/P50/P90 arrival dates per provider from the synthetic settlement history | Backend A | `guaranteed: false`; `422 INVALID_REQUEST`/`UNSUPPORTED_CURRENCY`; `503 ARRIVAL_DATA_UNAVAILABLE`; no holidays configured (`calendar_note`) |
| `GET /pricing-status` | which currencies `POST /quotes` can price now, and why not | Backend A | read only; runs the same gate as `POST /quotes`, saves nothing |
| `GET /risk/{payments,invoices,suppliers}/{id}/assessments?limit&offset` | paged history | Backend B (approved) | `X-Total-Count` header; oldest first; `limit` 1–200 |
| `Idempotency-Key` on `POST /risk/assessments` and `POST /reconciliation-runs` | retries | B and C (approved) | see §18 |

**Reconciliation view change (Backend C, Option A, approved):** after a confirmation,
later rows that only raise doubt no longer empty `confirmed`. Examples are an unreadable or
non-INR row with the reference, or a blank or unknown reference fitting only this payment.
Such rows are listed in `candidates` beside it. Only proof of a second debit still empties
`confirmed`. A UI must therefore show `confirmed` and `candidates` together. Backend B keeps
the 30-point floor while candidates exist, so scores are unchanged.

**Browser access:** the reference frontend in `frontend/` calls a same-origin proxy
(`frontend/server/proxy.mjs`). That proxy holds the service key server-side and adds it only
to `/risk` requests. It allow-lists paths and headers and listens on loopback only. See
`docs/local_demo.md`. It is not authentication.
