# Backend B status

1 January 2027. Base: `integration/complete-backend` (ea5824f) plus the Backend B completion
changes, which are not committed or pushed. All data is synthetic.

**Ready for team review. Not ready for production.**

## 1. Completed

- Backend C payment adapter, with paginated payment retrieval.
- Reconciliation results consumed from Backend C; malformed or mismatched results are rejected.
- Backend B's own bank matching removed.
- Amount gaps within 0.25% are not scored as a mismatch; every Backend C problem code stays
  visible, and a small gap with another problem still needs review.
- Missing or unresolved reconciliation is reported as not checked.
- Risk scoring, explanations, recommendations and append-only assessment history.
- Lifecycle rules: COMPLETED and credited are settled; RETURNED, FAILED, cancelled and rejected
  are not duplicates and are not overdue.
- Unconfirmed demo pricing is not used for the fee check or the anomaly model.
- Rules version `rules-1.1.0`.

## 2. Verification

- Full suite: 1207 passed, 8 skipped (data files or settings not provided), 3 expected failures
  that reproduce open Backend C defects.
- Backend B tests: 265 passed, plus those 3.
- Demo monitoring: 14 true positives, 1 false positive.
- The two-server end-to-end tests pass (2 passed).

## 3. Open Backend C dependencies (`docs/backend_c_handoff.md`)

- A later statement hides an earlier confirmed match.
- A paid Priority 3 invoice can be recorded again. Backend B flags it, but does not block it.
- A second debit in a later statement is not detected.
- The main app does not include the risk routes; Backend B runs as its own service.

## 4. Open team decisions

- Whether a `needs_review` suggestion (10 points, LOW) should require review.
- Whether a gap within 0.25% with another reconciliation problem should floor the score at 30
  (implemented in the V2 patch, not yet approved).

## 5. Known limits

- Assessment history is in memory and lost on restart.
- The risk API has no authentication.
- Supplier and invoice records come from CSV files, not from a live service.
- `new_country` problems in the synthetic data cannot be detected.
- 7 type-check warnings in `risk_anomaly.py`.
- The Data team's anomaly model has not been loaded or verified.
