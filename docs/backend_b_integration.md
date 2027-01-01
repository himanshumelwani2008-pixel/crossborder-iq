# Backend B integration

B calls `GET /payments/{id}`, the paged `GET /payments?limit=200&offset=N` (history) and
`GET /payments/{id}/reconciliation`. It never matches bank lines itself.

| Backend C result (structured fields) | Backend B |
|---|---|
| `reconciliation: null` | `reconciliation` not run; score at least 30 if the payment is `COMPLETED` or credited |
| `confirmed` not empty | no bank factor |
| `REFERENCE_DUPLICATE` | `BANK_DUPLICATE_REFERENCE` |
| `CURRENCY_NOT_INR` | `BANK_CURRENCY_MISMATCH` |
| method `reference_conflict` with `AMOUNT_MISMATCH`, gap above 0.25% | `BANK_AMOUNT_MISMATCH` |
| the same, gap within 0.25% and no other problem | warning only |
| the same, gap within 0.25% with another problem | `reconciliation` not run; score at least 30 |
| method `suggestion` with `REFERENCE_NOT_ON_PAYMENT` | `BANK_REFERENCE_MISMATCH` |
| other `suggestion` or `ambiguous` | `BANK_POSSIBLE_MATCH` |
| `needs_review` with status, date or invalid-data problems only | `reconciliation` not run; score at least 30 |
| `unmatched`, payment settled, sent date inside the statement | `BANK_UNMATCHED` |
| `unmatched` otherwise | warning |

`BANK_REFERENCE_MISMATCH` preserves an existing B check; the other suggestion cases are
`BANK_POSSIBLE_MATCH`.

Behaviour changes from B's former matcher: matching uses C's amount tolerance (larger of
INR 1 or 0.1%); the date window is 0 to 5 days after initiation (was 7); a wrong reference is
judged against every payment in the run. `EngineSettings.bank_amount_tolerance` affects only
risk scoring (see below); `bank_date_tolerance_days` no longer affects API assessments.

Legacy mock payments (IDs 1 to 3) lack invoice, supplier, amount and currency. B leaves them
out of history with a warning and answers an assessment of one with an invalid-response error.
B needs supplier and invoice CSVs (`CBIQ_DATA_DIR`) for its other checks: C does not serve them.
B keeps its assessments in memory; they are lost on restart.

## Rules added in January 2027

- In the monitoring stage, `reconciliation` appears in `checks_not_run` when there is no
  result, the statement does not cover the payment, or a review is unresolved. The
  assessment is then `INCOMPLETE` and data confidence is not HIGH.
- A response is rejected if its payment ID differs, or a `confirmed`, `unmatched` or
  `candidates` entry has the wrong result type or belongs to another payment.
- Payments with `pricing_approval` set are not used for the fee check or the anomaly model.
- A payment record without invoice, supplier, amount or currency returns 422.

## Requests to the Backend C owner (not changed by Backend B)

Details and a tested patch: `backend_c_handoff.md`.

1. **Keep earlier confirmed matches.** `latest_for` returns the newest run that looked at
   the payment, so a later statement for another period hides an earlier `matched` result.
2. **Mount the risk routes** in `app/main.py` with `build_router(service)` if one server is
   wanted. Today Backend B runs as its own service.
3. **Refuse an invoice already paid in Priority 3** (see `integration_review_2027-01-01.md`).

## Open team decision

A `needs_review` suggestion scores 10 (LOW) as `BANK_POSSIBLE_MATCH`. Raising it to the
review level is a scoring choice not made here.

## Amount tolerance

`bank_amount_tolerance` (0.25%, at least INR 1) decides only whether an amount gap is scored.
Every problem code Backend C reports is copied into the warnings. Backend C still marks gaps
above 0.1% as `needs_review`; Backend B does not change that result.
