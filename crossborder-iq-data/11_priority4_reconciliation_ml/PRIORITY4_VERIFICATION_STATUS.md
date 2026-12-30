# Priority 4 verification status

Checked: 2026-12-29

The supplied model outputs remain in this archive. Existing synthetic holdout metrics report precision 0.2015 and recall 0.4206 at the selected threshold. These are prototype metrics on planted synthetic labels and do not establish real-world anomaly detection performance.

A fresh verification run could not complete on this Windows host. Windows Application Control blocked NumPy's compiled `_common` DLL during import. The Google Colab runtime was available, but the supplied project archive was not uploaded, so the reproducibility, API scoring, and pytest checks were not run there.

The following checks remain open:
1. Run `scripts/train_priority4_anomaly_model.py` twice and confirm the holdout scores CSV is identical (`SAME`).
2. Post the sample payment to `/score` using the real model and confirm HTTP 200 with a score.
3. Run `python -m pytest -q` and confirm there are no failures.

No new model code was added and no result is reported as passed without execution.
