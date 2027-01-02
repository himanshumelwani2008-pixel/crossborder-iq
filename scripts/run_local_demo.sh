#!/usr/bin/env bash
# Starts the local full-stack demo: the FastAPI backend (with Backend B's risk
# routes mounted) and the frontend with its local proxy (BFF). Loopback only.
#
#   scripts/run_local_demo.sh           # Vite dev server on http://127.0.0.1:5173
#   scripts/run_local_demo.sh --built   # production build served by server/bff.mjs on :4173
#
# Synthetic data only. No user authentication exists: do not expose these ports.
# CBIQ_INTERNAL_API_KEY is generated for this run unless you set it; it is given
# only to the backend and the Node proxy, never to the browser.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
MODE="${1:-dev}"
PY="${PYTHON:-python3}"
DATA="${CBIQ_DEMO_DATA:-$ROOT/local-data/unofficial-8e11df9}"
STATE="${CBIQ_DEMO_STATE:-$ROOT/local-data/demo-state}"
BACKEND_PORT="${CBIQ_BACKEND_PORT:-8000}"

if [ ! -d "$DATA/10_priority3_synthetic_data" ]; then
  echo "Demo data missing. Run scripts/fetch_unofficial_demo_data.sh first (UNOFFICIAL synthetic data)." >&2
  exit 1
fi
if [ ! -d "$ROOT/frontend/node_modules" ]; then
  echo "Run (cd frontend && npm ci) first." >&2
  exit 1
fi
mkdir -p "$STATE"

export CBIQ_INTERNAL_API_KEY="${CBIQ_INTERNAL_API_KEY:-$("$PY" -c 'import secrets; print(secrets.token_urlsafe(32))')}"
export CBIQ_RISK_ROUTES=mounted
export CBIQ_DATA_DIR="$DATA/10_priority3_synthetic_data"
export CBIQ_DATA_PREFIX=priority3_
export CBIQ_PRIORITY3_DIR="$DATA/10_priority3_synthetic_data"
export CBIQ_FX_RATES_FILE="$DATA/12_live_data/fx_latest.json"
export CBIQ_ARRIVAL_HISTORY_FILE="$DATA/07_synthetic_demo_data/payments.csv"
export CBIQ_DB_PATH="$STATE/crossborder.db"
export CBIQ_RISK_DB_PATH="$STATE/risk.db"
export CBIQ_BACKEND_URL="http://127.0.0.1:$BACKEND_PORT"
unset CBIQ_CORS_ORIGINS  # the browser only talks to the same-origin proxy

pids=()
cleanup() { for pid in "${pids[@]}"; do kill "$pid" 2>/dev/null || true; done; wait 2>/dev/null || true; }
trap cleanup EXIT INT TERM

(cd "$ROOT" && exec "$PY" -m uvicorn app.main:app --host 127.0.0.1 --port "$BACKEND_PORT") &
pids+=($!)
for _ in $(seq 1 60); do
  if "$PY" -c "import urllib.request,sys; urllib.request.urlopen(sys.argv[1], timeout=1)" \
      "$CBIQ_BACKEND_URL/health" 2>/dev/null; then break; fi
  sleep 0.5
done

cd "$ROOT/frontend"
if [ "$MODE" = "--built" ]; then
  npm run build
  node server/bff.mjs &
else
  ./node_modules/.bin/vite &
fi
pids+=($!)
echo "Backend: $CBIQ_BACKEND_URL (API docs at $CBIQ_BACKEND_URL/docs). Databases in $STATE. Ctrl-C stops both."
wait -n
