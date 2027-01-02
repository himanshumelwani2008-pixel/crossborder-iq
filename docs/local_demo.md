# Local full-stack demo

Runs the backend and the frontend on your machine so you can enter an invoice, compare
providers, create and track a payment, upload a bank statement, see the reconciliation, run
a risk assessment and read the history. **Synthetic data only. No real money moves. There is
no user login: keep it on your own machine.**

## What runs

| Process | Address | What it is |
|---|---|---|
| FastAPI backend (`app.main:app`) | `http://127.0.0.1:8000` | Backend A + C, with Backend B's `/risk` routes mounted (`CBIQ_RISK_ROUTES=mounted`) |
| Frontend + local proxy (BFF) | `http://127.0.0.1:5173` (dev) or `:4173` (built) | React app; `/api/...` is forwarded to the backend by `frontend/server/proxy.mjs` |

The browser only talks to the proxy. The proxy is the only place that holds
`CBIQ_INTERNAL_API_KEY` and adds `X-Internal-Key`, and only to `/risk/...` requests. Both
processes listen on `127.0.0.1` only. The proxy also refuses other `Host` and `Origin`
values. This is a local demo safeguard, **not authentication and not production security**.

## 1. Install (once)

Needs Python 3.11 or 3.13 and Node 22.

```bash
python3 -m venv .venv && . .venv/bin/activate && pip install -r requirements-dev.txt
```

```bash
(cd frontend && npm ci)
```

## 2. Demo data (once)

The official Data package (`CrossBorderIQ_Updated_2026-12-29_Updated.zip`) has not been made
available. The demo uses the **unofficial** synthetic copy on branch
`upload/crossborder-iq-2026-12-29`, pinned to commit `8e11df9`. It is copied into
`local-data/` (ignored by git). Only three data folders are taken: 07 settlement history,
10 Priority 3 CSVs, and 12 FX snapshot. No code from that branch runs.

```bash
scripts/fetch_unofficial_demo_data.sh
```

Known gaps in that copy, shown in the app and never filled in:
- the FX snapshot has no EUR rate, so EUR quotes are `503 FX_RATE_UNAVAILABLE`;
- the snapshot is dated 2026-12-28, and no FX age limit exists, so its age is shown but not checked;
- every Priority 3 invoice already has a payment, so new payments use invoice IDs you type in;
  Backend B then reports `INVOICE_NOT_FOUND` and `SUPPLIER_UNKNOWN` for them, as it should.

## 3. Start

```bash
scripts/run_local_demo.sh            # dev server: http://127.0.0.1:5173
```

```bash
scripts/run_local_demo.sh --built    # production build: http://127.0.0.1:4173
```

The script creates a random `CBIQ_INTERNAL_API_KEY` for the run, unless you export one. It
gives that key only to the backend and the Node proxy. Databases are created on first use
in `local-data/demo-state/`: `crossborder.db` for quotes, payments and runs, and `risk.db`
for risk history. Both survive restarts; delete the folder to start again. API docs are at
`http://127.0.0.1:8000/docs`. Press Ctrl-C to stop both processes.

To use another Python, set `PYTHON=/path/to/python`.

## 4. Walk through

1. **Compare quotes**: invoice `INV-1001`, amount `1000.00`, USD → four ranked providers.
2. **Estimate arrival dates for USD** (link under the table).
3. **Pay with …** → supplier ID and name → **Create payment**.
4. On the payment page, choose **Mark INITIATED**.
5. **Reconciliation**: upload a CSV with a header row like this
   `bank_line_id,value_date,debit_inr,reference,description`. Use a row with today's date
   (IST), the payment's *Expected bank debit* and its *Bank reference*.
   Uploading the same file again returns the same saved run (Idempotency-Key).
   **Use a different invoice amount for each demo payment.** Two payments with the same debit,
   date and description cannot both be confirmed today. The second goes to review as
   `LINE_ALREADY_USED`, because Backend C ignores the reference when checking whether a debit
   already paid another payment (register C5; `docs/backend_c_decision_proposals.md` C4).
6. **Risk assessment** → **Run a new assessment** → score, factors and explanation.
7. **History** lists the assessments (paged) and payments (filters, paged).

## 5. Tests

```bash
python -m pytest -q
```

```bash
(cd frontend && npm run typecheck && npm run lint && npm test && npm run check:api && npm run build)
```

```bash
(cd frontend && PYTHON="$(command -v python)" npm run e2e)
```

The E2E suite starts its own real servers on ports 8100 and 4180–4182, with a fresh temporary
database, and needs the demo data from step 2.

## 6. Settings

| Variable | Read by | Default in the script |
|---|---|---|
| `CBIQ_INTERNAL_API_KEY` | backend, proxy (server side only) | random per run |
| `CBIQ_BACKEND_URL` | proxy | `http://127.0.0.1:8000` |
| `CBIQ_BFF_TIMEOUT_MS`, `CBIQ_BFF_PORT` | proxy | 30000, 4173 |
| `VITE_CBIQ_API_BASE_URL` | browser bundle | `/api` |
| `CBIQ_DB_PATH`, `CBIQ_RISK_DB_PATH` | backend | `local-data/demo-state/*.db` |
| `CBIQ_FX_RATES_FILE`, `CBIQ_ARRIVAL_HISTORY_FILE`, `CBIQ_DATA_DIR`, `CBIQ_PRIORITY3_DIR` | backend | the unofficial copy |

Never put `CBIQ_INTERNAL_API_KEY` in a `VITE_` variable or in a committed file.
