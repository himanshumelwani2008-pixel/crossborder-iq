# CrossBorder IQ data pack

Collected 26 December 2026 for HackIEEE 2027. Folders 01 to 06 hold real public data and rules. Folder 07 is made up. Folder 08 holds sample data from similar GitHub projects.

## Read this first

1. **Your idea needs a small change to fit the track.** The official theme is FinTech & Market Intelligence: use AI to analyse market behaviour, track what drives volatility and surface unusual patterns. A payment comparison tool alone fits weakly. Make USD/INR movement the centre: "Is today an unusual day to pay, why, and which route costs least?" Folder 02 is there for this.
2. **All code must be written during the event (2 to 3 January 2027).** This pack therefore has data and notes, no application or generator code. Pre-existing projects can lead to disqualification. Ask deep@computer.org whether a data pack prepared beforehand is fine, and declare it in your README.
3. **Never mix folder 07 with real results.** Say "synthetic" on screen and in the video.

## What is inside

| Folder | Use it for | Who needs it |
|---|---|---|
| 01_fx_rates | Mid-market rates, 2015 to 24 Dec 2026, plus an offline fallback | Backend A |
| 02_market_drivers | USD/INR beside oil, dollar index, VIX and US yields; event dates | Backend B, market insight |
| 03_payment_costs | Real fees, FX margins and speeds for India corridors | Backend A, pitch |
| 04_india_trade | Market size numbers | Pitch |
| 05_calendars | Public holidays for arrival estimates | Backend A |
| 06_compliance | Purpose codes, 2026 import rules, GST slabs, checklist | Backend B |
| 07_synthetic_demo_data | Suppliers, invoices, 500 payments, bank statement, answer keys | Everyone |
| 08_similar_github_projects | Test files and ideas from other projects | Everyone |

SOURCES.csv gives the link, terms and checksum for every file. DATA_DICTIONARY.md explains the columns.

## Cost formula

Your proposal's formula multiplies fixed fees by the invoice currency's rate. That is right for USD invoices only, because the provider fees are in USD. For EUR, GBP, SGD or JPY use:

    Cost (INR) = A*r*m + (1+t) * ( r_usd*(F + I) + r*p*A )

r is INR per invoice currency and r_usd is INR per USD. For USD invoices it equals your formula.

At 92.89 INR per USD (24 Dec 2026), with 18% GST:

| Route (made up) | USD 500 | USD 12,000 |
|---|---|---|
| Bank wire | Rs 4,727.17 (10.178%) | Rs 25,215.92 (2.262%) |
| Provider A | Rs 1,045.94 (2.252%) | Rs 12,497.42 (1.121%) |
| Provider B | **Rs 650.23 (1.400%)** | Rs 15,605.52 (1.400%) |
| Provider C | Rs 4,679.80 (10.076%) | **Rs 11,473.77 (1.029%)** |

The cheapest route changes with invoice size. Provider B charges no fee, yet costs more than A and C on the large invoice.

This simple formula leaves out GST on the currency conversion itself, which has its own slabs in 06_compliance/gst_currency_conversion_slabs.csv.

## Checks run on this pack

- ECB and Federal Reserve USD/INR rates differ by 0.08% on average (2,952 shared days; largest gap 1.2%).
- All 500 synthetic payment costs were recalculated and matched the formula.
- All 14 planted problems were caught by four simple rules, with no false alarms after a one-month start-up period. The data was built for those rules, so do not quote this as real-world accuracy.
- All 102 bank statement lines matched their answer key: 88 matched, 8 need review, 6 unmatched.

## Limits

- World Bank costs are for personal transfers of about USD 200 and 500, not business invoices. From India, they cover only Bangladesh, Nepal, Pakistan and Sri Lanka across all years. India to the US is not covered. Data ends in Q3 2025. A few total costs are negative because a provider beat the interbank rate.
- No free source was found for real per-bank business wire prices, so folder 07 uses invented ones.
- ECB rates are daily reference rates, set in Frankfurt. They can miss moves during the Indian day: the big rupee gain of 2 April 2026 may look smaller or fall on another date.
- Blanks in market_drivers_daily.csv are market holidays or late publication. Do not fill them with later values, as that leaks the future into a model.
- Holidays exclude India. Add RBI bank holidays from rbi.org.in. Synthetic payments skip weekends only.
- RBI rows marked "unverified" in events.csv need checking.

## Refresh the rate during the event

Latest FX reference rates are fetched from the pinned ECB dataset through `https://api.frankfurter.dev/v2/providers/ecb/rates` (no API key). The refresh script derives INR per foreign-currency unit from one EUR-base response. Both live and fallback files use the same schema: `rates` maps pair names (for example `USD_INR`) to `{name, value, as_of, fetched_at, source, status}` records. Never describe ECB reference rates as executable payment quotes.


## Priority 1 completion add-on
See `09_priority1_automation/PRIORITY1_COMPLETION_REPORT.md`.
New scripts:
- `scripts/refresh_fx_rates.py`: live Frankfurter v2 refresh with safe cache.
- `09_priority1_automation/validate_fx_sources.py`: compares Frankfurter/ECB USD-INR observations against Federal Reserve H.10.
New data:
- `01_fx_rates/fx_provider_comparison_daily.csv` and summary.
- `02_market_drivers/market_intelligence_features_daily.csv`
- `02_market_drivers/market_driver_return_correlations.csv`
- `02_market_drivers/market_driver_correlation_summary.csv`
- `02_market_drivers/events_audited.csv`
- `02_market_drivers/event_window_observations.csv`
- `09_priority1_automation/data_quality_report.json`

The refresh script is included but has not been run from this offline file-building environment. The archived historical datasets remain as supplied; the app should run the refresh script online and show the exact observation date.


## Priority 2 compliance update
Canonical Priority 2 compliance files are documented in `06_compliance/PRIORITY2_COMPLETION_REPORT.md`.
Use the `*_v2` / `*_2026` datasets and `compliance_checklist_v2.yaml`; old files are retained only for traceability. Regulatory and tax content is informational, not legal or tax advice.


## Priority 3 — synthetic transaction and anomaly data
See `10_priority3_synthetic_data/PRIORITY3_COMPLETION_REPORT.md` for generated datasets, scripts, validation, and model-evaluation limits. All Priority 3 records are synthetic demonstration data.


## Priority 4 — reconciliation and ML baseline
See `11_priority4_reconciliation_ml/PRIORITY4_COMPLETION_REPORT.md`. Run the reconciliation engine and Random Forest baseline with the scripts in `scripts/`. These are synthetic-data prototypes; see `MODEL_GOVERNANCE.md` before interpreting scores.


## Completion update (28 December 2026)

This archive contains implementation updates for the items marked partially completed in the supplied `CrossBorder IQ unfinished work.xlsx` workbook:

- Priority 1: market correlations and historical unusual USD/INR days are exposed through `/market/intelligence` and shown on the dashboard; the FX provider-comparison script was rerun.
- Priority 2: receipt purpose codes, GST Rule 34 data and the compliance checklist are exposed through the API and dashboard. See `docs/OFFICIAL_SOURCE_VERIFICATION_2026-12-28.md`.
- Priority 4: model training is reproducible, uses actual payment timestamps for chronological split, selects a recall-oriented threshold on train-only validation, and includes `scripts/score_new_payments.py`. Reconciliation now checks amount tolerance and date window even when references match.
- Live FX: historical API parsing has mocked-response coverage. Run `python scripts/check_live_services.py` on an internet-connected machine for real Frankfurter checks.
- RBI: feed addresses are confirmed from the official RBI RSS directory. Run the live-service check to verify actual feed responses.
- React: dashboard now shows market summary cards, history chart, correlations and unusual-day table. A Playwright desktop/mobile smoke test is included.
- Security: password login, signed HttpOnly session cookie, SQLite-backed shared rate-limit counters and dependency-audit instructions are included.
- FRED: integration is implemented, but a private API key is required.
- Deployment: deployment instructions are still not a completed deployment.

## Local setup

1. Copy `.env.example` to `.env`.
2. Set `CBIQ_ADMIN_PASSWORD` to a long unique password.
3. Set `CBIQ_SESSION_SECRET` to a random secret of at least 32 characters.
4. Add your own `FRED_API_KEY` if you want live FRED indicators.
5. Install dependencies: `python -m pip install -r requirements.txt`.
6. Start the server: `uvicorn backend.main:app --host 127.0.0.1 --port 8000`.
7. Open `http://127.0.0.1:8000` and sign in.

## Verification commands

```bash
python -m unittest discover -s tests -v
python scripts/validate_priority3_data.py
python scripts/run_priority4_reconciliation.py
python scripts/train_priority4_anomaly_model.py
python scripts/score_new_payments.py --input examples/new_payment_scoring_template.csv --output examples/new_payment_scoring_result.csv
python scripts/check_live_services.py
python scripts/security_dependency_audit.py
```

For a browser screenshot test, install the dev dependencies and browser once:

```bash
python -m pip install -r requirements-dev.txt
playwright install chromium
# In another terminal, run the API server with the same .env.
python tests/browser_smoke.py
```

The dependency audit and live-service checks require internet access. The FRED portion also requires `FRED_API_KEY`. For deployment, configure HTTPS and set `COOKIE_SECURE=true`. SQLite-backed rate limiting is shared across worker processes on one host sharing the same database file; for multi-host deployment, replace it with a shared Redis-backed limiter and use managed persistent database storage.

All payment, invoice, supplier, bank statement and model evaluation data in the demo folders are synthetic. Compliance files are reference information and require confirmation by an authorised dealer bank/professional for real transactions.

## Live external data (added 28 December 2026)

See `12_live_data/README.md`. The archive includes an official ECB reference-rate snapshot dated 24 December 2026, labelled CACHED, plus a refresh utility for ECB/Frankfurter, FRED (API key required), and official RBI RSS feeds. Run `python scripts/refresh_all_live_data.py` from the project root on an internet-connected machine. A bundled snapshot is not a continuously live feed.
