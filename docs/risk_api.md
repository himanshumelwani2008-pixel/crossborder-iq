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

**There is no authentication.** Keep it on 127.0.0.1 with synthetic data.

## Endpoints (implemented and tested)

| Method and path | Request | Success |
|---|---|---|
| `POST /risk/assessments` | `payment_id` **or** `payment`; optional `documents` list and `stage` | 201, assessment |
| `GET /risk/assessments/{id}` | none | 200, assessment |
| `GET /risk/assessments/{id}/explanation` | none | 200, explanation and factors |
| `GET /risk/payments/{payment_id}/assessments` | none | 200, list, oldest first |
| `GET /risk/invoices/{invoice_id}/assessments` | none | 200, list |
| `GET /risk/suppliers/{supplier_id}/assessments` | none | 200, list |

Errors: 404 unknown payment or assessment; 422 invalid input; 502 invalid
Backend C response; 503 Backend C unavailable. On 502 and 503 nothing is saved.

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
