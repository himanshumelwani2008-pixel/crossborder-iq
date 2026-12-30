# Priority 4 — reconciliation engine and ML anomaly baseline

## Reconciliation pipeline
1. Preserve source bank and payment rows.
2. Normalize references for matching while retaining originals.
3. Match unique exact references first.
4. Attempt unique exact INR debit amount only as a medium-confidence suggestion.
5. Leave zero-candidate and multi-candidate records in review/unmatched states.
6. Persist match method, reason, source IDs, and result status.

The demo is one-to-one. Production extensions must explicitly support partial payments, batched settlements (N:1), fee lines, refunds, chargebacks, currency differences, and controlled tolerances. Never force a match to improve match-rate metrics.

## ML pipeline
- RandomForestClassifier with preprocessing in a single scikit-learn Pipeline.
- Numeric scaling/imputation and categorical one-hot encoding.
- 70/30 holdout split.
- Only payment-initiation fields are used.
- Post-payment outcomes and target labels are excluded from features.
- Outputs anomaly score and binary review flag at a demo threshold of 0.5.

## Service boundary
The anomaly model produces a review signal, not a fraud finding, automatic payment block, legal determination, or account restriction. The reconciliation engine suggests matches; human confirmation remains necessary for amount-only candidates.
