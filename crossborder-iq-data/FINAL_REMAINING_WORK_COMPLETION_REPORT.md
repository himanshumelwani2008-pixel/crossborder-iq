# Remaining-work completion report — 28 December 2026

Source of requested tasks: `CrossBorder IQ unfinished work.xlsx`. This report distinguishes work completed in this archive from checks that require the user's own credentials, internet connection, browser or deployment account.

## Status summary

| Workbook item | Final status in this archive | Evidence / remaining external step |
|---|---|---|
| Priority 1 | COMPLETED locally | Correlation/unusual-day API + dashboard; comparison script rerun (2,952 overlaps, 16 >0.50% alerts). |
| Priority 2 | COMPLETED locally | Receipt-purpose, GST Rule 34 and compliance checklist API routes + UI; official source verification note. |
| Priority 4 | COMPLETED locally for prototype | Timestamp-sorted reproducible model; train-only threshold tuning; new-payment scoring CLI; amount/date checks for reference matches. |
| Live FX | PARTIALLY COMPLETED | Historical response test with mocked Frankfurter payload. Real HTTP check must be run locally with `scripts/check_live_services.py`. |
| RBI | PARTIALLY COMPLETED | Exact feed links verified against official RBI RSS directory. Actual feed retrieval must be tested on user's internet connection. |
| React frontend | PARTIALLY COMPLETED | Market cards, FX history chart, correlation table, unusual-day table and Playwright desktop/mobile test added. Browser screenshots were not run here because the Playwright Chromium executable is not installed. |
| Integration tests | PARTIALLY COMPLETED | 28 automated unit/API tests include mocked live history, auth, datasets and endpoints. Real external integration tests require internet and FRED key. |
| Security | PARTIALLY COMPLETED | Password login, signed HttpOnly session cookie, SQLite-backed rate limit and audit instructions added. Dependency vulnerability scan not run because pip-audit is not installed and requires internet. |
| FRED | BLOCKED | FRED API integration is implemented. A private FRED API key is required in `.env`; none was supplied. |
| Deployment | PENDING | No hosting provider/account/domain/production secrets were supplied; deployment not performed. |

## Implemented details

### Priority 1
- Added `/market/intelligence` endpoint serving the stored return correlations and unusual USD/INR days.
- Added dashboard correlation table and unusual-day table.
- Re-ran `09_priority1_automation/validate_fx_sources.py`.
- Result from included historical files: 2,952 shared rows; mean absolute difference 0.078857%; median 0.051202%; maximum 1.201685%; 16 observations exceeded the 0.50% review threshold. These are reference-series discrepancies, not proof that either source is wrong.

### Priority 2
- Added API/UI access for receipt purpose codes, GST Rule 34 data and the compliance checklist.
- Added `docs/OFFICIAL_SOURCE_VERIFICATION_2026-12-28.md`.
- RBI's consolidated FEMA 23(R)/2026-RB page states it is amended through 2 November 2026. CBIC Rule 34 distinguishes goods valuation using the CBIC Customs Act section 14 rate and services valuation using GAAP.
- Included purpose-code CSVs remain selected subsets; AD bank confirmation is required.

### Priority 4
- Rebuilt reconciliation with amount and date guardrails. A reference match is no longer automatically confirmed if amount/date checks fail.
- Amount/date-only candidate matches remain review suggestions and do not consume the payment.
- Re-trained Random Forest deterministically, sorting by `sent_at_ist`, tuning a threshold on a train-only validation slice, then evaluating the final chronological holdout.
- New holdout metrics: precision 0.2015, recall 0.4206, F1 0.2725, PR-AUC 0.3905, ROC-AUC 0.6730; threshold 0.338. Compared with the prior reported recall of 0.25, recall rose to 0.4206; precision decreased from 0.62 to 0.2015. Compared with the earlier reported 0.25 recall, recall improved, but precision decreased. Human review is mandatory; metrics are on synthetic planted labels only.
- Added `scripts/score_new_payments.py` to score incoming rows using the saved model bundle.

### Live services and RBI
- Frankfurter API uses the provider-pinned ECB endpoint. Frankfurter documents that rates are official-provider reference observations and can have publication-date differences; do not describe them as executable provider quotes.
- Official RBI RSS directory links Press Releases and Notifications feeds; feed URLs are confirmed. Network retrieval is left to the user-side test.
- FRED integration uses the documented `fred/series/observations` endpoint and requires a registered API key.

### Frontend and security
- Dashboard now displays market indicator summary cards, 90-day FX history, correlation observations and unusual days.
- Added login flow. Configure `CBIQ_ADMIN_PASSWORD` and `CBIQ_SESSION_SECRET` before using the API.
- Rate-limit counters are stored in SQLite, shared by processes that use the same database file on the same host. Multi-host deployments should use a shared Redis limiter.
- Added browser test script; actual screenshot run requires Playwright Chromium installed on user's machine.
- Added dependency audit wrapper; actual vulnerability scan not run.

## Verification executed in this build environment
- Python source compilation: 18 Python files passed.
- Frontend JavaScript syntax check with Node: passed.
- Unit/API test suite: 28 tests passed.
- Priority 3 data validator: PASS (5,000 payments, 5,000 invoices, 5,000 bank rows, 80 suppliers).
- Priority 1 provider comparison script: executed successfully.
- Priority 4 reconciliation, model training and new-payment scoring scripts: executed successfully.
- Playwright screenshot test: not run because the Chromium browser executable is not installed in this environment.
- Real HTTP service check: not run; this file-building Python environment has no direct outbound network access. The local check script is included.
- Dependency vulnerability scan: not run because `pip-audit` is not installed. The audit wrapper and dev dependency are included.

## Exact actions still required from the user

1. Copy `.env.example` to `.env`; set a private admin password and random 32+ character session secret.
2. Obtain a FRED API key and add it to `.env` if live FRED indicators are required.
3. On an internet-connected computer, run `python scripts/check_live_services.py`; inspect `LIVE_SERVICE_CHECK_REPORT.json`.
4. Install Playwright Chromium and run `python tests/browser_smoke.py`; inspect desktop and mobile screenshots.
5. Install/run `python scripts/security_dependency_audit.py`; resolve any reported vulnerable dependencies.
6. Choose a hosting provider, configure HTTPS, secrets, persistent database and `COOKIE_SECURE=true`; deployment remains pending.
7. Before a hackathon submission, obtain organizer confirmation on what pre-existing research/data/scripts/models may be brought into the event.

## Important limitations
- This is a working local prototype/data package, not a production payment processor.
- No real bank/provider payment API or live settlement status integration is included.
- No real user, bank, invoice or supplier records are included; all demo transaction data is synthetic.
- No live external service result is claimed by this report.
- No production deployment is claimed.
