# Backend C: tracking, reconciliation and integration plan

Audited 31 December 2026. Repository `main` at `bc169d0`; Data upload branch
`upload/crossborder-iq-2026-12-29` at `8e11df9`. Backend C was then added on
branch `backend-c/tracking-reconciliation`, which is not merged into `main`.

All data is synthetic. Passing tests do not make this production ready.

This page replaces the earlier phase notes. Examples were produced by running the code with invented test values.

## Endpoints

| Method and path | Purpose | Errors |
|---|---|---|
| `GET /health` | server check | |
| `POST /quotes` | priced routes, saved as an unchangeable quote (see backend_a_integration.md) | 422, 503 |
| `POST /payments` | record a payment from a saved quote (`quote_id`, `quote_digest`); never prices again | 404 `QUOTE_NOT_FOUND`; 409 `QUOTE_MISMATCH`, `QUOTE_EXPIRED`, `QUOTE_INTEGRITY_FAILED`, `QUOTE_UNAVAILABLE`, `QUOTE_ALREADY_USED`, `DUPLICATE_PAYMENT`, `DUPLICATE_REFERENCE`; 422 `UNKNOWN_PROVIDER`; 503 |
| `GET /payments`, `GET /payments/{id}` | records; filters status, supplier_id, invoice_id, source_generation | 404, 503 |
| `GET/POST /payments/{id}/status` | history and transitions | 404; 409 `TRANSITION_NOT_ALLOWED`, `READ_ONLY_PAYMENT`; 422 `REASON_REQUIRED` |
| `POST /reconcile` | preview against mock payments, not saved | 422 |
| `POST /reconciliation-runs` | reconcile and save; `payment_source` `mock`, `priority3` or `api`; optional `Idempotency-Key` | 409 `IDEMPOTENCY_KEY_REUSED`; 422; 503 `DATA_UNAVAILABLE`, `DATA_ERROR` |
| `GET /reconciliation-runs/{run_id}` | a saved run | 404 |
| `GET /payments/{id}/reconciliation` | newest run that included the payment, or `null` | 404 |

Transitions: CREATED to INITIATED or FAILED; INITIATED to PROCESSING or FAILED; PROCESSING to
COMPLETED, FAILED or RETURNED; COMPLETED to RETURNED. FAILED and RETURNED need a reason.
Priority 3 records are read only. Mock payment statuses live in memory; created payments and
runs are in SQLite.

## Reconciliation rules (`c-rules-1.1`, provisional)
Reference first. A match needs an eligible status, amount within the larger of INR 1 or 0.1%,
and a debit 0 to 5 days after initiation. One line matches at most one payment in a run.
Duplicates and ambiguity go to review. Without a reference there are suggestions only. Non-INR
lines are never compared. Each result has `problems: [{code, message, field}]`.

"Latest" means the newest run that included the payment, even if its statement covered a
different period; earlier runs stay retrievable by ID. Compare `statement_from`/`statement_to`.

## Where the tolerance comes from
The only written rule found is the Data team's `scripts/run_priority4_reconciliation.py`:
the larger of INR 1 or 0.1%, which C uses. No written Data or team approval of C's rules was
found, so they stay provisional. Known differences:

* The demo set (07) answer key labels reference matches with gaps up to 0.198% as matched
  (33 of 64 exceed 0.1%) and no-reference lines within 2% as matched. C sends the former to
  review. Priority 3 bank amounts are generated within 0.1%.
* 0.25% (B's former value) appears in no Data file.
* The Data script allows 7 days around `credited_date`; C allows 0 to 5 days after initiation.

## Security limits
There is no user authentication or authorisation. The internal key only gates beneficiary
accounts. Anyone who can reach the port can create payments and change statuses, so run it
locally. Accounts are stored in SQLite unencrypted. Logs carry IDs and counts, not accounts.

## Examples

### Create a payment

First `POST /quotes` (see backend_a_integration.md); then name the saved quote. All
examples on this page come from one run with invented test rates.

```http
POST /payments
{
 "quote_id": "QTE-8EF1103DA83B41D08F80BF7FC290B34D",
 "quote_digest": "b83afd55961263ce8f5c3c775577881cdcd8f5c012de3a9b1889ceb8c855ac7c",
 "invoice_id": "INV-DOC",
 "amount": "1000.00",
 "currency": "USD",
 "supplier_id": "SUP-DOC",
 "supplier_name": "Invented Supplier",
 "provider_id": "PROV_B"
}
```

`201`

```json
{
 "payment_id": "PAY-9B79821518EA",
 "source_generation": "api",
 "invoice_id": "INV-DOC",
 "supplier_id": "SUP-DOC",
 "supplier_name": "Invented Supplier",
 "provider_id": "PROV_B",
 "provider_name": "Provider B",
 "reference": "CBQ-1F38EE357B",
 "amount": "1000.00",
 "currency": "USD",
 "mid_market_rate": "83",
 "fx_markup_cost_inr": "1162.00",
 "fees_incl_gst_inr": "0.00",
 "total_cost_inr": "1162.00",
 "total_debit_inr": "84162.00",
 "expected_debit_source": "quote_synthetic_estimate",
 "status": "CREATED",
 "sent_at": null,
 "processing_start_date": null,
 "credited_date": null,
 "is_mock": true,
 "pricing_approval": "project_supported_unconfirmed",
 "quote_id": "QTE-8EF1103DA83B41D08F80BF7FC290B34D",
 "history": [
  {
   "status": "CREATED",
   "changed_at": "2026-12-31T21:50:10.941446Z",
   "changed_on": "2027-01-01",
   "reason": null
  }
 ],
 "expected_debit_inr": "84162.00"
}
```

### Change status

```http
POST /payments/PAY-9B79821518EA/status
{
 "status": "INITIATED"
}
```

`200`

```json
{
 "payment_id": "PAY-9B79821518EA",
 "status": "INITIATED",
 "is_mock": true,
 "history": [
  {
   "status": "CREATED",
   "changed_at": "2026-12-31T21:50:10.941446Z",
   "reason": null
  },
  {
   "status": "INITIATED",
   "changed_at": "2026-12-31T21:50:10.948712Z",
   "reason": null
  }
 ]
}
```

### Reconcile and save

```http
POST /reconciliation-runs
{
 "payment_source": "api",
 "transactions": [
  {
   "bank_line_id": "L1",
   "value_date": "2026-12-31",
   "debit_inr": "1.00",
   "reference": "CBQ-1F38EE357B",
   "description": "Invented Supplier"
  }
 ]
}
```

`201`

```json
{
 "run_id": "RUN-649C5159EA5A40C8",
 "created_at": "2026-12-31T21:50:10.954215Z",
 "rules_version": "c-rules-1.1",
 "payment_source": "api",
 "statement_from": "2026-12-31",
 "statement_to": "2026-12-31",
 "is_mock": true,
 "thresholds_are_provisional": true,
 "summary": {
  "matched": 0,
  "needs_review": 1,
  "unmatched_payment": 0,
  "unmatched_bank_transaction": 0
 },
 "results": [
  {
   "result": "needs_review",
   "method": "reference_conflict",
   "explanation": "Reference matches, but bank debit differs from the estimated outlay by Rs -84161.00; debit is -1 days from initiation (allowed 0 to 5)",
   "bank_line_id": "L1",
   "payment_id": null,
   "candidate_payment_ids": [
    "PAY-9B79821518EA"
   ],
   "amount_difference_inr": "-84161.00",
   "days_after_initiation": -1,
   "name_score": 100,
   "problems": [
    {
     "code": "AMOUNT_MISMATCH",
     "message": "bank debit differs from the estimated outlay by Rs -84161.00",
     "field": "debit_inr"
    },
    {
     "code": "DATE_OUT_OF_WINDOW",
     "message": "debit is -1 days from initiation (allowed 0 to 5)",
     "field": "value_date"
    }
   ]
  }
 ]
}
```

### Latest result for one payment

```http
GET /payments/PAY-9B79821518EA/reconciliation
```

`200`

```json
{
 "payment_id": "PAY-9B79821518EA",
 "reconciliation": {
  "run_id": "RUN-649C5159EA5A40C8",
  "created_at": "2026-12-31T21:50:10.954215Z",
  "rules_version": "c-rules-1.1",
  "statement_from": "2026-12-31",
  "statement_to": "2026-12-31",
  "confirmed": [],
  "unmatched": [],
  "candidates": [
   {
    "result": "needs_review",
    "method": "reference_conflict",
    "explanation": "Reference matches, but bank debit differs from the estimated outlay by Rs -84161.00; debit is -1 days from initiation (allowed 0 to 5)",
    "bank_line_id": "L1",
    "payment_id": null,
    "candidate_payment_ids": [
     "PAY-9B79821518EA"
    ],
    "amount_difference_inr": "-84161.00",
    "days_after_initiation": -1,
    "name_score": 100,
    "problems": [
     {
      "code": "AMOUNT_MISMATCH",
      "message": "bank debit differs from the estimated outlay by Rs -84161.00",
      "field": "debit_inr"
     },
     {
      "code": "DATE_OUT_OF_WINDOW",
      "message": "debit is -1 days from initiation (allowed 0 to 5)",
      "field": "value_date"
     }
    ]
   }
  ]
 }
}
```

## Evidence across runs (`c-rules-1.1`)

`GET /payments/{id}/reconciliation` takes every saved run into account. Saved runs never change.

* Same debit: date, amount, reference and description all agree. Line IDs may differ.
* **Proof of a second debit empties `confirmed`.** That is another *readable* debit with the
  payment's reference (different date, amount, reference or text), or the reference on two lines
  of one statement. Both debits are in `candidates` with `REFERENCE_DUPLICATE`.
* **Doubt keeps the confirmation (Option A, approved by Backend C; coordinator, 2027-01-02).** These later rows
  stay in `candidates` beside the unchanged `confirmed` entry, with their own codes:
  - a row with the payment's reference that is non-INR or has an unreadable amount or date;
  - a blank or unknown reference row that fits only this payment (unless it may belong to a
    payment still awaiting its debit, or repeats another payment's confirmed debit);
  - a debit that cannot be compared with a confirmation saved without line contents
    (`POSSIBLE_REPEAT_UPLOAD`).

  Such a row never creates a confirmation or proves a duplicate. Re-sending the same debit keeps
  the confirmation, and the doubt stays listed. Backend B reads both: the score is held at the
  unresolved floor (30), the same as before this change.
* A debit that confirmed one payment cannot confirm another (same date, amount and description).
* Rejected uploads that named a payment stay in `candidates`, also beside a confirmation.
* Suggestions and ambiguous lines (no usable reference) come from the newest run that had any.
* There is no way to resolve a review yet; a conflict stays, even after a mistyped row.

Two problem codes are added to the original 13:

| Code | Meaning |
|---|---|
| `POSSIBLE_REPEAT_UPLOAD` | cannot tell whether a later row is a repeat or a second debit |
| `LINE_ALREADY_USED` | may be a debit that already confirmed another payment |

### Retries: `Idempotency-Key` on `POST /reconciliation-runs` (approved by Backend C; coordinator, 2027-01-02)

| Request | Result |
|---|---|
| no key | a new run every time (unchanged) |
| same key, same `payment_source` and `transactions` | `201` with the run already saved, `Idempotent-Replayed: true`; nothing is saved |
| same key, different body | `409 IDEMPOTENCY_KEY_REUSED`; nothing is saved |
| malformed key | `422 INVALID_REQUEST` (1–100 characters from `A-Z a-z 0-9 . _ : -`) |

The key is checked and saved with the run in one write transaction, so concurrent retries
(also across worker processes) save one run. Keys are stored in `run_idempotency` and kept as
long as the run; no retention period has been decided. A statement sent again **without** a key
is a new run. Its evidence is compared with earlier runs as described above, so the same debit
never confirms twice.

### Runs saved before this version

Line contents were not stored, so no later row can be proven to be the same debit. A payment
confirmed before the upgrade stays confirmed until its debit appears again, then goes to review.
For `priority3` and `mock` runs only the statement date range is known, so a new match for another
payment dated inside it also goes to review. The upgrade only adds two tables; back up the database.

### Priority 3 invoices at payment creation

An `invoice_id` that reads as `P3INV<digits>` (ignoring case, spaces, punctuation and invisible
characters) is checked against the Data team's files before a payment is recorded:

| Response | When |
|---|---|
| 503 `DATA_UNAVAILABLE` / `DATA_ERROR` | the files are not set up or cannot be read |
| 409 `DUPLICATE_PAYMENT` | the invoice already has a live payment, here or in the files |
| 422 `UNKNOWN_INVOICE` | not in the invoice file |
| 409 `SUPPLIER_MISMATCH`, `INVOICE_CURRENCY_MISMATCH`, `INVOICE_AMOUNT_MISMATCH` | differs from the invoice file |

The stored invoice ID, supplier ID and supplier name come from the files. Other invoice IDs behave
as before; whether two suppliers may share an invoice number is still undecided.
