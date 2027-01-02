# CrossBorder IQ: backend completion report

Date: 2027-01-02. All data, prices and rates are synthetic.

> **Update (later on 2027-01-02):** `backend/completion` was pushed with authorisation and is on
> GitHub at `c2128d0`; nothing was merged. Later work (Backend A arrival and pricing-status
> routes, Backend B durable history and idempotency, Backend C Option A and upload idempotency,
> the frontend) is on `fullstack/completion` (pushed, not merged); see `FULLSTACK_COMPLETION_REPORT.md`.

**Classification: the whole backend is BLOCKED BY EXTERNAL OWNER.** Two reasons:
1. There is no user authentication or authorisation.
2. Backend C decisions remain open: matching window and thresholds, bank-transaction identity,
   review resolution, held payments and upload authorisation.

The 3 strict xfail markers were removed with Backend B's approval (2027-01-02, register B1).
The full suite now has no failures.

For frontend development against a local server, readiness is **COMPLETE WITH DOCUMENTED
LIMITATION** (see `FRONTEND_INTEGRATION_READINESS_REPORT.md`). Open decisions are listed
in `BACKEND_DEPENDENCY_REGISTER.md`.

What each label means here:

| Label | Meaning |
|---|---|
| Implemented | code exists on the branch |
| Tested | a test in the suite covers it |
| Verified | checked by an independent calculation or probe outside the normal tests |
| Approved | an owner approved it. Backend B's and Backend C's approvals of their changes were reported by the project coordinator on 2027-01-02 |

## 1. Repository audit

| Item | Finding |
|---|---|
| `main` | `bc169d0` (PRs #1 and #2 merged) |
| `integration/complete-backend` | `a4ac531`, unchanged. It does not contain Backend C's latest work. |
| `backend-a/final-integration` | `01062da`, on GitHub |
| `backend-c/remediation` | `b9eae08` (parent `be6dab7`), Backend C's latest published work |
| PR #3 `backend-a/multi-currency-config` | open, `f48a861`, not merged; its content is already in the integration branch |
| Backend B branch | none separate; Backend B's code lives in the integration branch |
| Reported `f789edb`, `6d1d007`, `dca2a27`, `backend-c/completion`, `backend-c/priority-4-matching` | **Not found** on GitHub (HTTP 422 "No commit found") or in any local clone. Nothing that depends on them could be verified (register C3). |
| Old checkout `/home/user/himanshumelwani2008-pixel/crossborder-iq` | 6 uncommitted user changes, untouched |

**Work branch** `backend/completion`, in worktree `/home/user/cbiq-complete` (since pushed: GitHub `c2128d0`):

| Commit | Parent(s) | What |
|---|---|---|
| `f5bc637` | `01062da`, `b9eae08` | local merge: Backend A final integration + Backend C remediation (no conflicts) |
| `cf219f8` | `f5bc637` | Backend B: typing fixes, no behaviour change (approved) |
| `5d7f188` | `cf219f8` | Backend C: unused test import (approved) |
| `d590677` | `5d7f188` | Backend A: optional CORS |
| `c3ffbc5` | `d590677` | Backend A: OpenAPI corrections, published documents, contract tests |
| `bdc36dc` | `c3ffbc5` | Tests: Backend C matching contract |
| `1134db7` | `bdc36dc` | Tests: real-HTTP stop/restart/concurrency |
| `4e1da08` | `1134db7` | Backend A: OpenAPI identical on 3.11/3.13; performance script |
| `3fdc893` | `4e1da08` | Docs: frontend guide, configuration |
| (this commit) | `3fdc893` | reports and dependency register |

## 2. Backend A

| Task | Status | Evidence |
|---|---|---|
| A1 Cost Engine, formula `A·r·m + (1+t)·r·(F+I+p·A)` | COMPLETE | 180 quote fields recomputed independently with 50-digit Decimal and `ROUND_HALF_UP`: 0 mismatches. USD fees converted at 50-digit precision. Existing tests: zero, negative, tiny, huge, NaN and Infinity inputs. |
| A2 Arrival Estimator | COMPLETE WITH DOCUMENTED LIMITATION | 136 tests. Timezone, cut-off, business days, holidays, nearest-rank P10/P50/P90, `INSUFFICIENT_DATA` gives no dates, ASCII-strict. Now also served by `GET /arrival-estimates` (`fullstack/completion`, `0c8b541`). |
| A3 Providers and currencies | COMPLETE WITH DOCUMENTED LIMITATION | Providers `BANK`, `PROV_A`, `PROV_B`, `PROV_C`. Classification below. |
| A4 `POST /quotes` | COMPLETE | Unicode-digit fix (`e97f98b`) has 18 regression tests; the contract tests validate replies against OpenAPI. |
| A5 Main application | COMPLETE WITH DOCUMENTED LIMITATION | `create_app()` with `app` kept. Risk routes are off by default; startup is refused without the key; 401 on all 6 routes; CORS optional. The key is a prototype gate, not user authentication. |
| A6 Adapter to Backend C | COMPLETE | Calls C's own reconciliation handler, fixing the `latest_for` / `sent_on` parity issue. Equal to Backend B's HTTP clients in every probe. `CBIQ_BACKEND_C_URL`: scheme check, slashes, prefix, 5 s timeout, unreachable → 503, no CSV fallback when set (22 tests plus a real-HTTP stop test). |
| A7 Documentation | COMPLETE | README, `docs/backend_a_integration.md`, `docs/backend_architecture.md`, `.env.example` (tracked: `git ls-files .env.example`), frontend guide |

**Currency and provider classification**

| Currency | Classification | Why |
|---|---|---|
| USD, JPY | Available | `project_supported_unconfirmed` (no written approval; `confirmed: false`) |
| EUR | Blocked by missing authoritative data | no approved EUR rate for the snapshot date → `503 FX_RATE_UNAVAILABLE` |
| GBP, SGD | Awaiting approval | `pending_data_confirmation` → 503 |
| AED, AUD, CAD | Awaiting approval | `pending_written_approval` → 503 |
| anything else | Unavailable | 422 `UNSUPPORTED_CURRENCY` |

All four providers are **Available** for every available currency. Their permanence is
unconfirmed (register D5).

## 3. Backend B

| Task | Status | Evidence |
|---|---|---|
| B1 Scoring policy (0.25%, 40, floor 30, duplicate 50) | COMPLETE | unchanged. Exercised end to end: `BANK_AMOUNT_MISMATCH` 40 (real HTTP), `BANK_DUPLICATE_REFERENCE` 50 (second debit on `b9eae08`) |
| B2 Evidence consumption (`from_view`) | COMPLETE | `REFERENCE_DUPLICATE` → 50; `LINE_ALREADY_USED` and `POSSIBLE_REPEAT_UPLOAD` → under review, not checked, no duplicate factor (Backend C's real code and synthetic views). Missing or invalid evidence is never a confirmation. |
| B3 Six routes | COMPLETE WITH DOCUMENTED LIMITATION | All 6 mounted and reachable over real HTTP. The contract test validates each reply against OpenAPI. Limitation: no per-user authorisation or data ownership (P2). |
| B4 B → C integration | COMPLETE | Real two-service tests (`test_end_to_end.py`, `test_backend_real_http.py`): C stopping → 503, history unchanged |
| B5 Three strict xfails | COMPLETE | Each fails on `a4ac531` and passes on `backend/completion` for the right reason. The markers were removed with Backend B's approval (2027-01-02); the tests stay. The markerless file still fails all three on `a4ac531` (3 failed, 3 passed), so they remain regression checks. |
| B6 Typing and lint | COMPLETE | 7 mypy errors fixed with no behaviour change (23,328-combination equivalence check); unused import removed. Approved (B2; coordinator, 2027-01-02). |
| B7 History persistence | COMPLETE WITH DOCUMENTED LIMITATION | Superseded on `fullstack/completion`: SQLite history (`CBIQ_RISK_DB_PATH`) and `Idempotency-Key`, approved by Backend B (B3, B7); retention undecided. |

## 4. Backend C

| Task | Status | Evidence |
|---|---|---|
| C1 Matching contract | COMPLETE WITH DOCUMENTED LIMITATION | 19 boundary tests through the API: days −1/0/5/6/7/8 with and without reference; ±tolerance; INR 1 floor. **Window is 0–5 days, not the 0–7 days stated in the brief** (register C1); code unchanged. |
| C2 Transaction identity | BLOCKED BY EXTERNAL OWNER | No identity fields exist (D9, D10). Nothing invented. |
| C3 Tightened duplicate rule (`dca2a27`) | BLOCKED BY EXTERNAL OWNER | the commit does not exist (C3) |
| C4 Invalid evidence keeps confirmation | COMPLETE | Was FAILED VERIFICATION on `b9eae08`. Option A implemented on `fullstack/completion` (`608bae0`) and approved by Backend C; Backend B's matching change approved (B9). |
| C5 Blank or wrong reference | COMPLETE | Was FAILED VERIFICATION; covered by Option A (C4 above). |
| C6 Resolutions endpoint | BLOCKED BY EXTERNAL OWNER | no contract; not implemented (C6) |
| C7 Held-payment release | BLOCKED BY EXTERNAL OWNER | no workflow (C7) |
| C8 Historical re-evaluation | BLOCKED BY EXTERNAL OWNER | policy needed (C8); upgrade indexing is covered by C's own tests |
| C9 Upload authorisation | BLOCKED BY EXTERNAL OWNER | no access control (C9, P1) |
| C10 `_could_reuse` false positive | COMPLETE WITH DOCUMENTED LIMITATION | still present on `b9eae08` (review only, never a confirmed duplicate); recorded (C5) |
| C11 `Idempotency-Key` | COMPLETE | Implemented on `fullstack/completion` (`608bae0`) and approved by Backend C (C10). |
| C12 Error contract | COMPLETE | all five agreed D8 errors plus `503 DATA_ERROR` observed with the `{"error": {code, message}}` envelope; all documented |
| Persistence and concurrency | COMPLETE | real HTTP with 2 worker processes: 10 parallel payments for one invoice → one 201 and nine 409; one quote used once; 12 parallel uploads → 12 runs and 1 confirmation; restart keeps payments, runs and evidence. Migration: `CREATE TABLE IF NOT EXISTS` plus one-time evidence indexing of old runs (C's upgrade tests, and a real upgrade from an `a4ac531` database in an earlier probe). No rollback; not destructive. |

## 5. Cross-backend integration

| Check | Status |
|---|---|
| Quote → payment → status → statement → risk in one server, real HTTP | COMPLETE (`test_backend_a_two_servers.py`) |
| C and B as two services over HTTP | COMPLETE (`test_end_to_end.py`, `test_backend_real_http.py`) |
| Backend C unavailable, invalid, missing or partial evidence → never confirmed | COMPLETE |
| No duplicated pricing, matching or scoring | COMPLETE (grep, and the adapters call the owners' own functions) |
| Startup in every mode, including refusals | COMPLETE |

## 6. Frontend readiness

COMPLETE WITH DOCUMENTED LIMITATION. Details: `FRONTEND_INTEGRATION_READINESS_REPORT.md`.

## 7. Verification results (branch `backend/completion`, HEAD after this commit)

**Commands:**

```
python -m pytest -q                      # without Data files
CROSSBORDER_DATA_DIR=<unofficial> CBIQ_REAL_PRIORITY3_DIR=<…>/10_priority3_synthetic_data \
  CBIQ_DEMO_DIR=<…>/07_synthetic_demo_data python -m pytest -q
python -m mypy app backend
python -m mypy --strict --follow-imports=silent <Backend A files> backend/risk_anomaly.py scripts/export_openapi.py
ruff check --isolated --select F,E9 app backend tests scripts
python scripts/measure_performance.py
```

**Results:**

| Check | Python 3.13.18 | Python 3.11.18 |
|---|---|---|
| Full suite, no Data files | **1430 passed, 9 skipped, 0 failed** (after removing the markers; before: 1427 passed, 3 failed) | identical |
| Full suite, unofficial data copy | 1434 passed, 2 skipped, 3 failed (strict XPASS). Run **before** the markers were removed; not rerun since | identical |
| mypy `app backend` (project settings) | 0 errors in 56 files (was 7) | 0 errors |
| mypy `--strict`, Backend A files + `risk_anomaly.py` | 0 errors in 20 files | — |
| mypy `--strict`, whole tree (information) | 157 errors in 19 files owned by B and C | — |
| ruff F/E9 | clean | — |
| ruff broad default rules (no linter is configured) | 432 findings, mostly style (Decimal spelling, annotation syntax, import order). The 12 B023 findings are false positives. | — |
| OpenAPI validation | both documents valid (openapi-spec-validator 0.9.0) | valid |

**Skips:**
* Without data (9): the Data ZIP, local data folders, and one Backend B test that skips
  once C refuses a second payment.
* With the unofficial copy (2): the ZIP check, and that same Backend B test.

**Tests added since `01062da`: 59**
* `test_backend_a_cors.py`: 27
* `test_frontend_contract.py`: 10
* `test_backend_c_matching_contract.py`: 19
* `test_backend_real_http.py`: 3

**Other test changes:** one unused import removed from each of two B and C test files, and
one fixture line added to the Backend A mounting tests. No assertion was weakened and no
test was removed.

**Performance** (one worker, 4 CPUs, synthetic data; no target exists):

| Operation | 3.13 median | 3.11 median |
|---|---|---|
| Quote | 3.7 ms | 3.8 ms |
| Payment | 3.3 ms | 3.5 ms |
| Risk assessment | 53 ms | 55 ms |
| 10,000-line statement | 0.69 s | 1.0 s |
| 10 concurrent clients | 286 requests per second | 286 requests per second |

## 8. Changed files (vs the local merge `f5bc637`)

| File | Change |
|---|---|
| `app/integration/cors.py` | new |
| `app/integration/risk.py` | security scheme, documented errors, strict typing |
| `app/main.py` | CORS, OpenAPI corrections, return types |
| `backend/risk_anomaly.py` | typing only |
| `scripts/export_openapi.py`, `scripts/measure_performance.py` | new |
| `docs/openapi/*.json` | new |
| `docs/frontend_backend_integration.md` | new |
| `docs/backend_a_integration.md`, `docs/backend_architecture.md`, `README.md`, `.env.example`, `requirements-dev.txt` | updated |
| `tests/test_backend_a_cors.py`, `tests/test_frontend_contract.py`, `tests/test_backend_c_matching_contract.py`, `tests/test_backend_real_http.py` | new |
| `tests/test_backend_a_risk_mounting.py`, `tests/test_priority3_payments.py`, `tests/test_risk_service.py` | one line each |
| the three reports | new |

**Database and migrations:** no change. **API behaviour:** no reply changed, except that
CORS headers appear when `CBIQ_CORS_ORIGINS` is set. The OpenAPI descriptions were
corrected.

## 9. Final blockers (updated for `fullstack/completion`)

See the register for the full list. The ones that stop "complete":

| Blocker | Owner | Decision | Impact | Safe interim |
|---|---|---|---|---|
| Date window 0–5 vs 0–7 | Backend C | confirm (C1) | days 6–7 go to review | conservative |
| User authentication and authorisation | Project lead | mechanism and ownership model (P1, P2) | nothing user-facing is protected | local only |
| Official Data package and approvals | Data | D1–D11 | currencies and identity limited | refused, never guessed |
| Merge `fullstack/completion` | the user | PR and merge authorisation (C13, P6) | integration branch behind | pushed, not merged |
| `_could_reuse` false positive, transaction identity | Data + Backend C | D9 (C5) | similar debits go to review | review, never a false confirmation |
