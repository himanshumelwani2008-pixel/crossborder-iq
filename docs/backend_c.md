# Backend C: tracking, reconciliation and integration plan

Audited 31 December 2026. Repository `main` at `bc169d0`; Data upload branch
`upload/crossborder-iq-2026-12-29` at `8e11df9`. Backend C was then added on
branch `backend-c/tracking-reconciliation`, which is not merged into `main`.

All data is synthetic. Passing tests do not make this production ready.

## 1. Existing architecture audit

| Area | Finding |
| --- | --- |
| `main` | Backend A only: `backend/cost_engine.py`, `backend/arrival_estimator.py` and their models, docs, tests |
| Backend C | Was on no branch at audit time; now on `backend-c/tracking-reconciliation` only |
| Backend B | **Not in any branch.** `risk_engine.py`, `risk_history.py`, `risk_reconciliation.py` could not be inspected. Status reported by the team: 195 tests passed, `rules-1.1.0` |
| Data | On the upload branch under `crossborder-iq-data/`, not merged into `main` |
| Second API | `crossborder-iq-data/backend/main.py` is a separate FastAPI app with password login, SQLite and its own `/health` |

Backend C before Phase 3: `app/main.py` (`GET /health`), `app/routers/payments.py`
(`GET` and `POST /payments/{id}/status`), `app/services/tracking.py` (status rules),
`app/services/payment_store.py` (in memory), `app/mocks/payments.py`,
`app/schemas/payment.py`, `tests/test_tracking.py` (20 tests).

## 2. Folder structure

```text
app/
  main.py                         edited: adds the reconciliation router
  mocks/payments.py
  mocks/payment_details.py        NEW, TEMPORARY money details
  routers/payments.py
  routers/reconciliation.py       NEW
  schemas/payment.py
  schemas/reconciliation.py       NEW
  services/tracking.py
  services/payment_store.py
  services/payment_records.py     NEW, joins tracking with details
  services/reconciliation.py      NEW, matching rules
scripts/evaluate_reconciliation.py NEW
tests/test_tracking.py            unchanged
tests/test_reconciliation.py      NEW
docs/backend_c.md                 this file
requirements.txt                  adds rapidfuzz
requirements-dev.txt
```

`app/` sits beside `backend/` at the repository root, so Backend C can later
`import backend.cost_engine` without moving anyone's files.

## 3. API

`POST /reconcile`. Stateless: it saves nothing and changes no payment.

Request (up to 10,000 lines):

```json
{"transactions": [{"bank_line_id": "L1", "value_date": "2026-12-02",
  "debit_inr": "250000.00", "reference": "MOCK-REF-2",
  "description": "OUTWARD REMITTANCE MOCK SUPPLIER TWO INC"}]}
```

Response fields:

- `is_mock`, `thresholds_are_provisional`
- `summary`: count of each result type
- `results[]`: `result`, `method`, `explanation`, `bank_line_id`, `payment_id`,
  `candidate_payment_ids`, `amount_difference_inr` (bank minus estimate),
  `days_after_initiation`, `name_score`

`bank_line_id` is required. A missing or invalid date or amount does not reject
the request: that line is returned as `needs_review`.

## 4. Matching logic

Each bank line gets exactly one result. A payment is matched at most once.

1. **Invalid data** (date, amount, repeated line ID): `needs_review`.
2. **Duplicate reference** on bank lines or payments: `needs_review`.
3. **Reference match**: `matched` only if the status is INITIATED, PROCESSING or
   COMPLETED, the amount is within tolerance and the date is within the window.
   Otherwise `needs_review`, listing every reason.
4. **No usable reference**: candidates need an amount within 6%, a date in the
   window and a supplier name score of 85 or more (or no name to compare).
   One candidate: a suggestion for review. Several: `needs_review` as ambiguous.
   None: `unmatched_bank_transaction`.
5. **Payments left over** (INITIATED, PROCESSING, COMPLETED, RETURNED) that no
   line matched or listed: `unmatched_payment`.

The expected rupee figure is an **estimate**. A difference is reported, never
explained away. A foreign-currency invoice amount is never compared with a
rupee debit.

Supplier name is read from the free-text `description`, because the statement
has no counterparty field. It never overrides a reference.

### Thresholds (all provisional)

| Rule | Data team script (`run_priority4_reconciliation.py`) | Backend C default |
| --- | --- | --- |
| Amount | larger of Rs 1 or 0.1% | same |
| Date | up to 7 days either side of `credited_date` | 0 to 5 days after initiation |
| Supplier name | not used | 85 or more, suggestions only |
| No reference | suggestion only | same (`auto_match_without_reference=False`) |
| Review band | none | 6% |

Why the date differs: in the demo set (07) bank dates fall 0 to 4 days after the
send date; in the larger set (10) they fall 1 to 5 days after it, mostly equal to
the credit date. Backend C knows the initiation date before settlement, and a
0 to 5 day window covers both.

### Difference from Backend B's `risk_reconciliation.py`

Backend C decides which bank debit paid which tracked payment. It gives no risk
score. Backend B's module could not be inspected, so its role is not described
here. Compare the two once it is shared, to avoid duplicate work.

## 5. Test results

| Run | Result |
| --- | --- |
| Backend C alone | 71 passed (20 existing, 51 new) |
| Temporary copy of `main` with Backend C added | 357 passed, 1 skipped |

Demo set 07 (102 bank lines, with the Data team's answer key):

| Settings | Same label as key | Wrong payment matched |
| --- | --- | --- |
| Default (0.1%, reference required) | 45 of 102 | 0 |
| 2% tolerance and no-reference matching on | 102 of 102 | 0 |

Under the default, 57 lines the key calls matched go to review.
**The 102 of 102 is not independent validation**: the key states its own rules
(within 2%, within 5 days, similar name) and the data was generated from them.
The team must choose the tolerance; real statements are needed to validate it.

Reproduce: `python -m scripts.evaluate_reconciliation PATH/07_synthetic_demo_data`

## 6. Backend A integration plan (not yet built)

**Method: direct Python calls.** It is a plain module with no server, and its
guide says Backend C owns the FastAPI app and calls it.

Confirmed in code:

- `compare_routes(invoice, providers, mid_market_rate, tax_rate) -> CostComparison`
- `compare_arrivals(initiated_at, providers, history, corridor=None, settings=..., initiation_timezone=None) -> ArrivalComparison`
- Money is `Decimal`; invalid input raises `ValueError`.
- The field is **`total_rupee_outlay`**. `total_inr_outlay` is not in the repository.
- For all 144 USD payments in demo set 07, its `total_rupee_outlay` equals the
  Data team's `total_debit_inr` (difference Rs 0.00).

**Blocker:** fees must be in the invoice currency. The demo providers have USD
fees, so EUR, SGD and other non-USD invoices raise `ValueError`.

Planned flow: create payment, call `compare_routes`, user picks a quote, store
`total_rupee_outlay`, rate and provider on the payment as a fixed snapshot.
Map `ValueError` to HTTP 422. Pass `parse_settlement_records` only valid
calendars. Windows needs `tzdata` for the arrival estimator.

## 7. Backend B integration plan (blocked on its code)

**Method: undecided.** If it is an importable module, call it directly. If it
runs as its own service, use HTTP with timeouts and a "risk check unavailable"
result. "Updated API response models" were reported, but that does not show
which of the two it is.

Known from the team report only: history is append-only,
`history_gaps_raise_score` defaults to False, results include
`data_confidence`, version `rules-1.1.0`. Evaluation is on synthetic data.

Backend C will own payment records; Backend B keeps assessment history. They
link by `payment_id` only. A failed or missing risk check must never be shown
as "low risk".

**Needed:** the package, function or endpoint signatures, request and response
models, and its errors.

## 8. Unresolved team dependencies

| Question | What the repository shows | Needs |
| --- | --- | --- |
| Who owns supplier and invoice records? | CSVs prepared by Data; no owner of live records | Team |
| How are IDs generated and shared? | Data uses `PAY0001`, `INV0001`, `SUP006`; Backend C uses integers | Data and C |
| How does B get payment status? | Cannot tell | B and C |
| Fields available before execution | A needs amount, currency, rate, tax, provider config | B to list its own |
| Settlement and bank data after execution | Data files have `credited_date`, `debit_inr`, `value_date` | Data: what a real feed gives |
| Errors between services | A raises `ValueError`; B unknown | B and C |
| Authentication | Only in the Data app; none in Backend C | Team |
| Shared database or APIs? | No database in A or C; SQLite in the Data app | Team |
| Which FastAPI app is the main one? | Two exist | Team |
| What does `value_date` mean? | The two data sets differ | Data |
| Amount tolerance | Script 0.1%, demo key 2% | Team |

## 9. Persistence and security recommendation

- Persist in SQLite (through SQLAlchemy) once IDs are agreed. Backend C owns
  `payments`, `status_history` and confirmed matches. Backend B keeps its own
  risk history. No module reads another's tables.
- Today, matches are not saved, so two statements could each match the same
  payment. One-to-one holds within one request only.
- **Backend C has no authentication or authorization.** Run it locally only.
- Before sharing it: require login, restrict who can read payment and risk
  history, keep secrets in an untracked `.env`, and never log account numbers,
  statement lines or amounts.

## 10. Next steps

1. Review `backend-c/tracking-reconciliation` and open a pull request.
2. Get Backend B's package.
3. Agree IDs, the main app, the tolerance and provider fee currencies.
4. Build the Backend A adapter and payment creation.
5. Add persistence, then authentication.

## Run on Windows (PowerShell, repository root)

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt tzdata
.\.venv\Scripts\python.exe -m pytest tests -v
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload
```

## Milestone 1: payment records (read-only)

| Endpoint | Purpose |
| --- | --- |
| `GET /payments` | Filters: `status`, `supplier_id`, `invoice_id`, `source_generation` (`priority3`, `mock`). `limit` 1-200 (default 50), `offset`. |
| `GET /payments/{payment_id}` | One payment with its history. |

Data: set `CBIQ_PRIORITY3_DIR` to the folder with `priority3_payments.csv`,
`priority3_invoices.csv`, `priority3_bank_statement.csv` and
`priority3_supplier_master.csv`. If unset, `crossborder-iq-data/10_priority3_synthetic_data`
in the project root is used when present. Restart the server after changing files.

Windows PowerShell:

    $env:CBIQ_PRIORITY3_DIR = "C:\path\to\10_priority3_synthetic_data"
    uvicorn app.main:app --reload

Behaviour:

- IDs are strings, exactly as in the source.
- Money is a JSON string. Missing values are `null`, never zero.
- `expected_debit_inr` is the source `total_debit_inr`, a synthetic estimate. It is never recalculated.
  Actual bank debits are loaded but not exposed yet.
- `value_date` (bank entry) is never used as `credited_date` (beneficiary credit).
- Imported history has `changed_at: null` where the source gives only a date.
- Beneficiary account numbers are never returned.
- `provider_name` is `null`: the four canonical files do not contain it.
- Mock payments 1, 2, 3 appear as `source_generation: "mock"`. Priority 3 records cannot be updated.
- Errors: 404 `NOT_FOUND`; 422 bad or unknown query parameter; 503 `DATA_UNAVAILABLE`
  (no Priority 3 folder) or `DATA_ERROR` (a file breaks a rule; names file, row and field).
- `priority3_status` in the list shows whether the data was loaded.

Not included: authentication, payment creation, reconciliation of imported records, Backend A and B.

## Quote API (needs Backend A from PR #3)

`POST /quotes` with `{"invoice_id": "INV-1", "amount": "1000.00", "currency": "USD"}`.
Backend A's `quote_invoice_routes` does all pricing, conversion and ranking; `providers.json` is the only price source.
Nothing is saved, and imported Priority 3 figures are never repriced.

| HTTP | Code | When |
| --- | --- | --- |
| 200 | | Every provider ranked, cheapest first, with `provider_id` and `provider_name` |
| 422 | `INVALID_REQUEST`, `UNSUPPORTED_CURRENCY` | Bad request or currency |
| 503 | `FX_RATE_UNAVAILABLE`, `PRICING_UNAVAILABLE` | A rate or Backend A is not available |

Set `CBIQ_FX_RATES_FILE` to a rate file such as `crossborder-iq-data/12_live_data/fx_latest.json`. There is no default.
Only rates with the same `as_of` as USD are used. That snapshot has no EUR or AED rate. No maximum rate age is enforced.
Success and failure examples: `phase4a_contract.md`, section 9, and `/docs` (OpenAPI).
