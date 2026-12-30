# Priority 3 methodology and integration guide

## Generated dataset
- 5,000 fully synthetic cross-border payment scenarios.
- Fixed seed: `20261226`; generation is repeatable.
- 8% planted anomaly rate, stratified across seven scenario types.
- Related invoice, supplier-master, and bank-statement rows are generated with stable join keys.
- No personal information or real bank-account data is used.

## Scenario catalogue
1. Duplicate-like payment: repeated supplier and amount pattern.
2. Unusual amount: amount multiplied by a large factor relative to a typical synthetic payment.
3. New-country / new corridor: supplier country appears in the synthetic supplier universe; this is a scenario label for future supplier/corridor controls, not proof of suspicious conduct.
4. Changed beneficiary: beneficiary token differs from supplier master.
5. Delayed settlement: lifecycle delay deliberately extended.
6. Fee outlier: synthetic fee component deliberately elevated.
7. Reference mismatch: payment reference deliberately malformed / inconsistent with statement reference.

## Reproducibility
```bash
python scripts/generate_priority3_data.py --rows 5000 --seed 20261226
python scripts/evaluate_priority3_baseline.py
```
Use another seed for a separate experiment and record it in the experiment log. Do not overwrite the frozen evaluation set when tuning thresholds.

## Recommended model-development protocol
- Chronological split, not random split, for payment/time-series data.
- Fit supplier baselines and preprocessing only on training history. Do not use settlement delay, credited date, or other post-payment outcomes as initiation-time features; delayed-settlement detection belongs in a separate post-payment monitoring model.
- Keep ground-truth labels in a separate table.
- Report precision, recall, F1, PR-AUC, confusion matrix, and per-anomaly recall; do not rely on accuracy with rare anomalies.
- Compare rules against logistic regression / tree baselines only after feature leakage review.
- Validate on real, authorised, de-identified transactions before any operational use.
- Treat a model score as a review signal, never an automatic accusation or payment block.

## Reconciliation
Start with deterministic exact reference matching. For unmatched lines, use a transparent candidate score from amount difference, date distance, currency-normalised value, and counterparty-name similarity. Keep ambiguous cases in `needs_review`; do not force a match. The answer key is evaluation-only and must not be exposed to the matching algorithm.
