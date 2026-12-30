# CrossBorder IQ app

## Run
    pip install -r requirements.txt
    cp .env.example .env    # add your FRED key
    uvicorn main:app --app-dir backend --env-file .env
Open http://localhost:8000. API docs: /docs. Tests: `python -m unittest discover -s tests`.

## API
- /health
- /live/rates?amount=&src=&dst=
- /live/history?currency=&days=7..1825
- /live/market
- /live/rbi-announcements
- /data/{payments|anomalies|reconciliation|compliance|purpose-codes}?q=&limit=&offset=

LIVE: fetched by this request. CACHED: last successful response. FALLBACK: bundled dated file.

## Deploy (not performed)
Run the same uvicorn command with `--host 0.0.0.0` behind an HTTPS proxy, with a persistent DATABASE_PATH. Add authentication before using any real data.

## Audit and test report (26 Dec 2026)
- The supplied ZIP had no React app, FastAPI, database, FRED or RBI code.
- 17 unit/API tests passed (12 existing, 5 new). A jsdom check rendered all 7 tabs; RBI showed its error state (no internet).
- Priority 3 validation passed. Priority 4 reconciliation summary reproduced.
- ML metrics did not reproduce: shipped precision/recall 0.62/0.25, rerun 0.33/0.28 (scikit-learn 1.9.1; original version not recorded).
- 4,769 of 4,910 matched bank lines differ from the payment by over INR 1 (all within 0.1%). The engine does not compare amounts on reference matches.

## Known limitations
- Frankfurter, FRED and RBI were not called for real. RBI feed URLs are unverified.
- "US Dollar Index" uses FRED's broad index DTWEXBGS, which is not ICE DXY.
- Not tested in a real browser or on a phone. React loads from cdnjs, so the UI needs internet.
- Rate limit is per process. No authentication.
