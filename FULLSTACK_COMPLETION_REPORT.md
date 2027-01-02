# CrossBorder IQ: full-stack completion report

Date: 2027-01-02. Branch `fullstack/completion` (local, **not pushed**), built on
`backend/completion` (GitHub `c2128d0`). All data, prices, rates and results are synthetic.
"For owner review" means the owner has not approved the change in writing.

## A. Backend A

| Item | Status | Evidence |
|---|---|---|
| Arrival Estimator API `GET /arrival-estimates` | COMPLETE | `0c8b541`. Wraps the library unchanged (same results as a direct call); 24 tests. Cut-offs come from `providers.json`; `guaranteed: false`; no holidays configured (stated in `calendar_note`) |
| `GET /pricing-status` (frontend needs availability without creating quotes) | COMPLETE | `27a661d`. Runs the same gate as `POST /quotes` and saves nothing; 5 tests |
| Currency restrictions | COMPLETE (unchanged) | USD, EUR and JPY priced; GBP and SGD `pending_data_confirmation`; AED, AUD and CAD `pending_written_approval` |
| FX | COMPLETE WITH DOCUMENTED LIMITATION | No freshness policy (`not_established`); never substituted. The unofficial snapshot has no EUR, so EUR gives `503 FX_RATE_UNAVAILABLE` |

## B. Backend B

| Item | Status | Evidence |
|---|---|---|
| B1 Durable history (restart, multi-worker, ordering, paging, append-only, idempotent schema) | COMPLETE WITH DOCUMENTED LIMITATION: for owner review | `496a1d8`; `CBIQ_RISK_DB_PATH`; 40 tests plus a real 2-worker HTTP test. Retention not decided, so nothing is deleted |
| B2 `Idempotency-Key` on `POST /risk/assessments` | COMPLETE: for owner review | A retry replays the saved record; another body gets 409; a new key is an intentional reassessment |
| B3 OpenAPI enums; standalone 422 | COMPLETE: for owner review | Values unchanged. The two error envelopes are **kept**; callers are not broken |
| B4 0.25% / 40 / floor 30; REFERENCE_DUPLICATE, LINE_ALREADY_USED, POSSIBLE_REPEAT_UPLOAD | COMPLETE | Unchanged. The duplicate 0-point `BANK_DUPLICATE_REFERENCE` entry is deliberate (highest weight per group) and pinned as `[50, 0]` |
| Engine reads candidates beside a confirmation (needed by C1) | COMPLETE: **needs Backend B compatibility approval** | `608bae0`; every pinned score equals its earlier value (40/30/30/30/30/30/30) |
| B5 `cf219f8` typing | Verified earlier (23,328 combinations identical). **No written owner approval exists**; none is claimed |

## C. Backend C

| Item | Status | Evidence |
|---|---|---|
| C1 Keep confirmations when later evidence is only doubtful | COMPLETE: for owner review, **needs Backend B approval** (register C4/B9) | `608bae0`. Unreadable amount or date, non-INR, blank reference, wrong reference and a possible repeat upload keep the confirmation and are listed as candidates. Two genuinely distinct debits, or the same reference twice in one statement, still remove it. The same debit uploaded twice stays confirmed. 10 old C tests updated to the new rule with the same checks; 2 new |
| C2 Matching window 0–5 vs 0–7 | BLOCKED BY EXTERNAL OWNER | Not changed (0–5). Days −1/0/5/6/7/8 pinned; proposal in `docs/backend_c_decision_proposals.md` |
| C3 Thresholds | BLOCKED BY EXTERNAL OWNER | Provisional, unchanged |
| C4 `_could_reuse` false positive | BLOCKED BY EXTERNAL OWNER (needs Data D9) | Reproduced in the live demo: a second payment with the same debit, date and text goes to review (`LINE_ALREADY_USED`). Never a false confirmation. Documented in the demo guide |
| C5 Resolutions endpoint | NOT STARTED (proposal only) | contract not confirmed; proposal written |
| C6 Held payments | NOT STARTED (by design) | no release authority invented |
| C7 Upload authorisation | BLOCKED BY EXTERNAL OWNER | no project-lead policy |
| C8 Upload `Idempotency-Key` | COMPLETE: for owner review | 10 tests plus a real 2-worker and restart HTTP test |
| C9 Error contracts | COMPLETE WITH DOCUMENTED LIMITATION | unchanged; adds `IDEMPOTENCY_KEY_REUSED` |

## D. Frontend

| Item | Status |
|---|---|
| React 19 + Vite 7 + TypeScript 5.9 in `frontend/`, 8 screens, real APIs, no mock data | COMPLETE |
| Types generated from OpenAPI (`npm run check:api` guards staleness); one client with timeouts, both error envelopes, retries only for safe requests | COMPLETE |
| Loading, empty and error states; 400/401/403/404/409/422/502/503/504, timeout and invalid replies | COMPLETE (unit tests and E2E) |
| Key never in the browser: BFF `server/proxy.mjs` (loopback, allow-listed paths and headers, Host/Origin checks, replies containing the key withheld, no source maps) | COMPLETE WITH DOCUMENTED LIMITATION: not authentication, not production-secure |

## E. Integration

Start with `scripts/fetch_unofficial_demo_data.sh`, then `scripts/run_local_demo.sh`
(`docs/local_demo.md`). Verified in this session:

| Check | Result |
|---|---|
| Backend suite, Python 3.13.18 / 3.11.18 | 1513 passed, 9 skipped / 1513 passed, 9 skipped |
| mypy `app backend` | 0 errors (62 files). Strict mypy is clean on the new and changed Backend A/B files. It reports 59 errors in modules those files import (`reconciliation.py`, `risk_engine.py` helper `refs`, etc.), none on new lines |
| ruff (F, E9) | clean |
| OpenAPI | both documents valid; identical when generated on 3.11 and 3.13; no drift |
| Frontend: tsc, eslint, vitest, build | pass; 41 unit tests |
| Playwright E2E, real servers (backend on 3.13 and on 3.11) | 12 passed each. Covers invoice → quotes → arrival → payment → status → CSV statement → reconciliation → retry replay → risk → explanation → reassessment → paged history, plus 503/422/404 (both formats)/409/403/real 502/real 401/timeout/invalid JSON/empty states, and key checks on every request, reply and bundle file |
| Dev server | served modules contain no key; the server refuses to serve process environment and databases (403) |

## F. Data

The official package is **still unavailable**. The demo and the data-dependent test runs use
the unofficial copy from branch `upload/crossborder-iq-2026-12-29` (`8e11df9`), labelled
`NOT_OFFICIAL.txt`. It is not described as official.

**Suite with that copy, after the xfail removal:** 1520 passed, 2 skipped on 3.13 and on 3.11.

**Gaps in that copy:**
- no EUR rate;
- snapshot dated 2026-12-28;
- holiday calendars only for US/GB/DE/SG;
- every Priority 3 invoice already paid.

The archive's own `frontend/index.html` is a separate demo for a different server (`/auth`,
`/live`, `/score`); it was not used.

## G. Git state

| Ref | State |
|---|---|
| `main` | `bc169d0` (GitHub) |
| `backend/completion` | `c2128d0` (GitHub; pushed with authorisation) |
| `backend-a/final-integration` | `01062da` (GitHub) |
| `integration/complete-backend` | `a4ac531`, untouched |
| PR #3 | open, not merged |
| `fullstack/completion` | local only, in `/home/user/cbiq-fullstack`. Commits after `c2128d0`: `0c8b541`, `496a1d8`, `608bae0`, `27a661d`, `7a2d21e`, `e967c1a`, plus the documentation commit that adds this report. Nothing was pushed, amended, force-pushed or merged, and no PR was opened |

## H. Readiness verdict

| Area | Status |
|---|---|
| Backend A | COMPLETE WITH DOCUMENTED LIMITATION (pricing approvals and FX policy pending with Data) |
| Backend B | COMPLETE WITH DOCUMENTED LIMITATION (new work awaits Backend B's written approval; retention undecided) |
| Backend C | BLOCKED BY EXTERNAL OWNER (window, thresholds, identity, resolutions, held payments, upload authorisation; C1/C8 await approval) |
| Unified API | COMPLETE WITH DOCUMENTED LIMITATION (two error formats kept; OpenAPI valid, no drift) |
| Frontend | COMPLETE WITH DOCUMENTED LIMITATION (local demo; no login) |
| Full-stack demo | COMPLETE WITH DOCUMENTED LIMITATION (local only; unofficial synthetic data; use distinct amounts per payment, see C4) |
| Production readiness | BLOCKED BY EXTERNAL OWNER (no user authentication or authorisation, official data, and owner approvals) |

The application as a whole is **not complete**: the owner decisions above remain open.
