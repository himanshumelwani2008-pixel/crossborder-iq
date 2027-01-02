# Backend B API and integration

## Run it

```bash
pip install -r backend/requirements-risk.txt
CBIQ_DATA_DIR=/path/to/07_synthetic_demo_data \
  python -m uvicorn --factory backend.risk_api:create_app --port 8001
```

Interactive docs: `http://127.0.0.1:8001/docs`. On Windows PowerShell, set the
variable first with `$env:CBIQ_DATA_DIR="C:\path\to\07_synthetic_demo_data"`.

| Variable | Meaning |
|---|---|
| `CBIQ_DATA_DIR` | Dataset folder (required, read only) |
| `CBIQ_DATA_PREFIX` | `priority3_` for the larger dataset |
| `CBIQ_BACKEND_C_URL` | Read payments from Backend C instead of the CSV |
| `CBIQ_SCORE_URL`, `CBIQ_SCORE_PASSWORD` | Data team scoring app (both needed) |
| `CBIQ_RISK_DB_PATH` | SQLite file for assessment history. Unset: in memory, lost on restart |

**There is no authentication.** Keep it on 127.0.0.1 with synthetic data.

## Endpoints (implemented and tested)

| Method and path | Request | Success |
|---|---|---|
| `POST /risk/assessments` | `payment_id` **or** `payment`; optional `documents` list and `stage` | 201, assessment |
| `GET /risk/assessments/{id}` | none | 200, assessment |
| `GET /risk/assessments/{id}/explanation` | none | 200, explanation and factors |
| `GET /risk/payments/{payment_id}/assessments` | optional `limit` (1–200), `offset` | 200, list, oldest first |
| `GET /risk/invoices/{invoice_id}/assessments` | optional `limit`, `offset` | 200, list, oldest first |
| `GET /risk/suppliers/{supplier_id}/assessments` | optional `limit`, `offset` | 200, list, oldest first |

History replies carry `X-Total-Count`, the full number of records. Without `limit`, the
whole history is returned, as before.

Errors: 404 unknown payment or assessment; 409 `Idempotency-Key` conflict; 422 invalid
input (`{"detail": [...]}` for field validation, `{"detail": "<text>"}` for the other
checks); 502 invalid Backend C response; 503 Backend C unavailable. On 409, 502 and 503
nothing is saved.

### Retries: `Idempotency-Key` (optional)

| Request | Result |
|---|---|
| no key | a new assessment every time (unchanged behaviour; an intentional reassessment) |
| new key | a new assessment, saved together with the key |
| same key, same body | the **same** assessment, `201`, header `Idempotent-Replayed: true`; nothing new is saved |
| same key, different body | `409`, nothing saved |
| same key while the first request is still running | `409` "still being assessed"; retry shortly |

A key is 1–100 characters from `A-Z a-z 0-9 . _ : -`. A request that fails (404, 502,
503) does not use up its key. A reservation left by a request that died mid-assessment
can be taken over after 60 seconds; if the original request then finishes, its save is
refused with `409` and nothing is stored, so one key never names two assessments. Keys are kept as long as the history: no retention
period has been decided, so nothing is deleted. Two requests for the same payment with
different keys (or none) are two assessments, never treated as duplicates.

### Durable history

With `CBIQ_RISK_DB_PATH` set, history is stored in SQLite (`backend/risk_history_sqlite.py`):
- append-only, oldest first, unique `assessment_id`;
- each save is one transaction, together with its idempotency key;
- it survives restarts and is shared by several worker processes.

The tables are created if missing and never altered or emptied.

### Confirmation with rows for review (approved by Backend B; coordinator, 2027-01-02)

Backend C may now list `candidates` beside a `confirmed` debit (its Option A). The engine
used to return early on any confirmation. It now scores those candidates like any other
under-review evidence, keeps the unresolved floor (30), and adds the warning "A confirmed
bank debit exists, but Backend C lists other bank rows for this payment for review." A
confirmation with no candidates still scores nothing. `tests/test_reconciliation_evidence.py`
pins the resulting scores (40/30/30/30/30/30/30), which equal the scores before the change.

### Values (OpenAPI enums)

| Field | Values |
|---|---|
| `risk_level` | `LOW`, `MEDIUM`, `HIGH`, `CRITICAL` |
| `recommendation` | `CONTINUE_STANDARD_CHECKS`, `REVIEW_REQUIRED`, `MANUAL_REVIEW_BEFORE_PAYMENT` |
| `risk_factors[].severity` | `LOW`, `MEDIUM`, `HIGH`, `UNKNOWN` |
| `assessment_status` | `COMPLETED`, `INCOMPLETE` |
| `data_confidence` | `HIGH`, `MEDIUM`, `LOW` |

**The same factor code can appear twice.** The engine lists each bank line as evidence but
counts only the highest weight in each group, so a second `BANK_DUPLICATE_REFERENCE` shows
`points: 0`. That is evidence, not an error. The score counts it once.

Request example:

```json
{"payment_id": "PAY0499", "documents": ["invoice", "purchase_order"]}
```

`stage` is `monitoring` (default) or `pre_payment`, which ignores bank lines
and settlement times.

Inline `payment` fields: `payment_id`, `invoice_id`, `supplier_id`, `amount`,
`currency` (required); `reference`, `beneficiary_account`, `sent_at`, `status`,
`provider_id`, `total_debit_inr`, `mid_market_rate`, `fx_markup_cost_inr`,
`fees_incl_gst_inr`, `total_cost_inr`, `credited_date` (optional). Send decimals as strings.

## Assessment record

`assessment_id`, `payment_id`, `invoice_id`, `supplier_id`, `risk_score`,
`risk_level`, `recommendation`, `risk_factors` (code, category, severity,
weight, points, reason, recommended_action, evidence), `risk_explanation`,
`assessment_status` (`COMPLETED` or `INCOMPLETE`), `checks_not_run`,
`data_quality_warnings`, `assessed_at` (UTC), `model_version`,
`settings_fingerprint`, `input_fingerprint`, `input_snapshot` (accounts masked),
`data_confidence`, `insufficient_history`.

Each assessment is a new record. Earlier ones are never overwritten.

## Backend C: two options

**In the same Python app** (no HTTP contract needed):

```python
app.include_router(build_router(service))   # expose the routes
record = service.assess_payment(payment)    # or call directly
```

**Over HTTP (PROPOSED, not agreed, not known to exist):**

| Endpoint Backend C would provide | Returns |
|---|---|
| `GET /payments/{payment_id}` | One payment object, or 404 |
| `GET /payments` | JSON array of payment objects (needed for duplicate checks) |

Fields are the inline `payment` fields above. Settlement checks need
`status`, `sent_at`, `provider_id` and `credited_date`. Pagination and authentication are
not designed yet. Backend B never writes to Backend C.

## Data team scoring app

`POST /auth/login` then `POST /score`, as written in
`crossborder-iq-data/backend/main.py`. Backend B sends the 11 fields only when
all are available, uses `review_flag`, and treats any failure as "no score".
