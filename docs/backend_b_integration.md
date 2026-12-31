# Backend B integration

B calls `GET /payments/{id}`, the paged `GET /payments?limit=200&offset=N` (history) and
`GET /payments/{id}/reconciliation`. It never matches bank lines itself.

| Backend C result (structured fields) | Backend B |
|---|---|
| `reconciliation: null` | warning "Not reconciled"; no bank factor |
| `confirmed` not empty | no bank factor |
| `REFERENCE_DUPLICATE` | `BANK_DUPLICATE_REFERENCE` |
| `CURRENCY_NOT_INR` | `BANK_CURRENCY_MISMATCH` |
| method `reference_conflict` with `AMOUNT_MISMATCH` | `BANK_AMOUNT_MISMATCH` |
| method `suggestion` with `REFERENCE_NOT_ON_PAYMENT` | `BANK_REFERENCE_MISMATCH` |
| other `suggestion` or `ambiguous` | `BANK_POSSIBLE_MATCH` |
| status, date or invalid-data problems only | warning |
| `unmatched`, payment settled, sent date inside the statement | `BANK_UNMATCHED` |
| `unmatched` otherwise | warning |

`BANK_REFERENCE_MISMATCH` preserves an existing B check; the other suggestion cases are
`BANK_POSSIBLE_MATCH`.

Behaviour changes from B's former matcher: amount tolerance is now C's (larger of INR 1 or
0.1%, was 0.25%); the date window is 0 to 5 days after initiation (was 7); a wrong
reference is judged against every payment in the run. `EngineSettings.bank_amount_tolerance`
and `bank_date_tolerance_days` no longer affect API assessments.

Legacy mock payments (IDs 1 to 3) lack invoice, supplier, amount and currency. B leaves them
out of history with a warning and answers an assessment of one with an invalid-response error.
B needs supplier and invoice CSVs (`CBIQ_DATA_DIR`) for its other checks: C does not serve them.
B keeps its assessments in memory; they are lost on restart.
