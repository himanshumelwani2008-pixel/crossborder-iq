# CrossBorder IQ — Priority 3 completion report

Prepared: 2026-12-26

## Delivered
- Deterministic synthetic-data generator (5,000 rows; fixed seed 20261226).
- Related payment, invoice, supplier-master and bank-statement tables.
- Separate ground-truth labels for seven planted anomaly scenarios.
- Transparent chronological holdout evaluation baseline (initiation-time features only; settlement delay excluded from initiation-time scoring).
- Holdout predictions and precision/recall/F1/confusion-matrix counts.
- Data dictionary, schema contract, methodology and model-leakage guardrails.
- Referential-integrity validation script and unit tests.

## Run locally
```bash
python scripts/generate_priority3_data.py --rows 5000 --seed 20261226
python scripts/validate_priority3_data.py
python scripts/evaluate_priority3_baseline.py
python -m unittest discover -s tests -v
```

## Baseline result on synthetic holdout
- Holdout size: 1,500 transactions.
- Precision: 0.8667; recall: 0.619; F1: 0.7222.
- Confusion counts: TP=78, FP=12, FN=48, TN=1362.
These are results against planted synthetic labels only and must not be described as real-world fraud accuracy.

## Important interpretation
The records and provider names are synthetic. The planted anomaly labels are not real fraud labels. The included baseline is an explainable rule-based demonstration, not a trained or production-ready AI model. Its metrics only measure detection of deliberately planted scenarios in a synthetic holdout set. Do not claim real-world fraud accuracy from these results.

## Canonical files
See `10_priority3_synthetic_data/PRIORITY3_DATA_DICTIONARY.md` and `PRIORITY3_METHODOLOGY.md`. The generated CSVs are under the same folder. Scripts live under `scripts/`; tests under `tests/`.

## Integration advice
- Keep labels and answer keys on the evaluation side only.
- At payment initiation, do not use settlement outcomes or later bank statement data as features.
- Keep all model outputs as review flags, not automatic adverse decisions.
- For reconciliation, exact reference match first; fuzzy matching only creates ranked candidates and ambiguous items remain `needs_review`.
- Validate with appropriately authorised real-world data before production use.
