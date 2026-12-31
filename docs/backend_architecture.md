# Backend architecture

Everything is a synthetic prototype. No money moves and no price is a real provider price.

```
Data files (07 pricing, 12 FX, 10 Priority 3)
        |
Backend A  backend/cost_engine, route_quotes, fx_snapshot     (library)
        |
Backend C  app/  : /quotes  /payments  /reconciliation-runs   (service 1, SQLite)
        |  HTTP
Backend B  backend/risk_*  : /risk/assessments                (service 2)
```

| Area | Owner | Rule |
|---|---|---|
| Canonical data, provider identity | Data | Read only here; data files are not committed |
| Pricing, approval status, FX checks | Backend A | The only pricing engine |
| Payments, tracking, reconciliation | Backend C | The only matcher |
| Risk factors and recommendations | Backend B | Reads C's result; never re-matches |

`backend/risk_bank.py` calls C's `reconcile` function for offline CSV datasets, so
offline and HTTP modes use one ruleset. `backend/risk_reconciliation.py` is now used
only by the offline evaluation script (`risk_evaluate.py`), not by any API.

## Start

```bash
python -m venv .venv
.venv/bin/pip install -r requirements-dev.txt      # Windows: .venv\Scripts\pip
.venv/bin/uvicorn app.main:app --port 8000         # Backend C (with A)
```

Risk service, in a second terminal (bash):

```bash
export CBIQ_DATA_DIR=crossborder-iq-data/10_priority3_synthetic_data
export CBIQ_DATA_PREFIX=priority3_
export CBIQ_BACKEND_C_URL=http://127.0.0.1:8000
.venv/bin/uvicorn --factory backend.risk_api:create_app --port 8001
```

PowerShell uses `$env:CBIQ_DATA_DIR = "..."`. API pages: `/docs` on each port.

## Environment variables

| Variable | Used by | Default | Meaning |
|---|---|---|---|
| `CBIQ_FX_RATES_FILE` | C | `crossborder-iq-data/12_live_data/fx_latest.json` | FX snapshot |
| `CBIQ_DEMO_MODE` | C | off | `1` also quotes unconfirmed pricing (USD, EUR, JPY), labelled `confirmed: false` |
| `CBIQ_DB_PATH` | C | `data/crossborder.db` | SQLite file |
| `CBIQ_PRIORITY3_DIR` | C | `crossborder-iq-data/10_priority3_synthetic_data` | Priority 3 CSVs; optional |
| `CBIQ_INTERNAL_API_KEY` | C and B | unset | Same value on both lets B read beneficiary accounts |
| `CBIQ_DATA_DIR`, `CBIQ_DATA_PREFIX` | B | required, empty | Supplier and invoice reference CSVs |
| `CBIQ_BACKEND_C_URL` | B | unset | Unset = offline CSV mode |
| `CBIQ_SCORE_URL`, `CBIQ_SCORE_PASSWORD` | B | unset | Optional anomaly model (not exercised in this work) |

Without the internal key, C withholds accounts and B's beneficiary check does not run;
B reports that in `checks_not_run`.

## Data files

`crossborder-iq-data/07_synthetic_demo_data/providers.json` is in the branch. Fetch the rest
from the Data team's branch (do not commit them):

```bash
git fetch origin upload/crossborder-iq-2026-12-29
git restore --source=FETCH_HEAD --worktree -- crossborder-iq-data/12_live_data crossborder-iq-data/10_priority3_synthetic_data
```

A stale or invalid FX file blocks only new pricing:

| Operation | With a stale FX file |
|---|---|
| `POST /quotes` and `POST /payments` for otherwise quotable currencies | 503 `FX_RATE_STALE` |
| Listing and reading payments, status history and changes | works |
| `/reconcile`, reconciliation runs and results | works |
| Risk assessment of existing payments | works |

The FX snapshot on that branch was observed on 2026-12-28, so it is past the 72-hour
limit: quotes answer `FX_RATE_STALE` until the Data team supplies a newer file.
Python 3.11+. Dependencies are in `requirements.txt` and `requirements-dev.txt`.
