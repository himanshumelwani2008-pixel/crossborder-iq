# CrossBorder IQ — Priority 4 completion report

Prepared: 2026-12-26

## Delivered
- Explainable reconciliation engine: exact reference first, unique exact amount fallback, no forced ambiguous matches.
- Reconciliation output with match method, confidence band and human-readable reason.
- Random Forest anomaly-detection baseline with preprocessing pipeline.
- Chronological 70/30 holdout metrics, PR-AUC, ROC-AUC, classification report and scored holdout rows.
- Feature-group importance and serialized model bundle.
- Architecture and API contracts, governance limitations, and automated tests.

## Run
```bash
python scripts/run_priority4_reconciliation.py
python scripts/train_priority4_anomaly_model.py
python -m unittest discover -s tests -v
```
Requires Python 3.10+, pandas and scikit-learn (tested with scikit-learn 1.8.0).

## Production readiness limits
This is a hackathon prototype using synthetic data only. It is not a production banking reconciliation system or fraud detector. The reconciliation demo is one-to-one and has only exact-reference / exact-amount matching. Real implementations need source-specific parsers, currency and direction checks, date windows, fees/FX tolerances, partial and batch matching, idempotency, access controls, audit logging, human approval, and validation with authorised real datasets.
