# CrossBorder IQ: full-stack completion report

Date: 2027-01-02 (final completion stage). Branch `fullstack/completion`, built on
`backend/completion` (`c2128d0`). All data, prices, rates and results are synthetic.

**Approvals.** The project coordinator stated on 2027-01-02 that Backend B and Backend C have
approved their relevant changes. Those are marked **approved** below. The approval documents
themselves are not in the repository. A small Backend B fix made after that statement
(`4511114`) is listed separately, for Backend B to note.

## A. Backend A

| Item | Status | Evidence |
|---|---|---|
| Cost Engine, pricing configuration | COMPLETE WITH DOCUMENTED LIMITATION | Unchanged. USD, EUR and JPY priced as `project_supported_unconfirmed`. GBP and SGD (`pending_data_confirmation`) and AED, AUD and CAD (`pending_written_approval`) return `503 PRICING_NOT_APPROVED` |
| Arrival Estimator API `GET /arrival-estimates` | COMPLETE | `0c8b541`. Same results as calling the library directly; 24 tests; `guaranteed: false`; no holiday calendars configured (stated in the reply) |
| `GET /pricing-status` | COMPLETE | `27a661d`. Runs the same gate as `POST /quotes`; saves nothing; 5 tests |
| FX | COMPLETE WITH DOCUMENTED LIMITATION | No freshness policy (`not_established`); rates are never substituted. The unofficial snapshot has no EUR, so EUR returns `503 FX_RATE_UNAVAILABLE` |

## B. Backend B

| Item | Status | Evidence |
|---|---|---|
| Durable SQLite history (restart, several workers, oldest first, paging with `X-Total-Count`, append-only) | COMPLETE, approved | `496a1d8`. Tests include 3 processes × 10 writers and a real 2-worker HTTP server. **Retention undecided**: nothing is deleted |
| `Idempotency-Key` on `POST /risk/assessments` | COMPLETE, approved | A retry replays the saved assessment; another body gets `409`; no key or a new key is an intentional reassessment |
| Follow-up `4511114` (after the approval) | COMPLETE, for Backend B to note | If a key was taken over after 60 s or released, a late save is refused with `409`, so one key never names two assessments. 4 new tests; scoring untouched |
| OpenAPI enums, standalone 422 | COMPLETE, approved | values unchanged |
| Candidates beside a confirmation (needed by Option A) | COMPLETE, approved | `608bae0`. Pinned scores unchanged (40/30/30/30/30/30/30) |
| Thresholds, weights, unresolved floor (0.25% / 40 / 30) | COMPLETE (preserved) | unchanged; pinned by existing tests |
| `cf219f8` typing fixes | COMPLETE, approved | equivalence checked earlier on 23,328 combinations |
| One error format (B6) | Not changed (decision open, not blocking) | both formats kept; the frontend reads both |

## C. Backend C

| Item | Status | Evidence |
|---|---|---|
| Historical confirmations kept on doubtful later evidence (Option A) | COMPLETE, approved | `608bae0`. Invalid amount or date, non-INR, blank or wrong reference and a possible repeat upload keep the confirmation and are listed for review. Two distinct debits, or one reference on two lines, still remove it. The same debit twice stays confirmed |
| Statement upload `Idempotency-Key` | COMPLETE, approved | 10 tests, plus real HTTP with 2 workers and a restart. Key retention undecided (kept with the run) |
| Duplicate handling (`REFERENCE_DUPLICATE`, `LINE_ALREADY_USED`, `POSSIBLE_REPEAT_UPLOAD`) | COMPLETE (preserved) | unchanged codes; tests pass |
| C4 false positive (`_could_reuse`) | BLOCKED BY EXTERNAL OWNER | A second debit with the same amount, date and text but its own reference goes to review. Reproduced in the demo. Needs an authoritative bank-transaction identity (Data D9) and Backend C's rule. Never a false confirmation |
| Matching window (0–5 vs 0–7) and thresholds | BLOCKED BY EXTERNAL OWNER | unchanged (0–5 days; INR 1 or 0.1%); boundaries pinned. No decision has been given |
| Review-resolution endpoint | NOT STARTED: contract not confirmed | proposal in `docs/backend_c_decision_proposals.md` |
| Held-payment release | NOT STARTED: no authority defined | no release authority invented |
| Upload authorisation | BLOCKED BY EXTERNAL OWNER | needs user identity (P1/P2) |

## D. Frontend

| Item | Status |
|---|---|
| Journey: invoice → provider comparison → arrival estimates → payment creation and tracking → statement upload → reconciliation → risk assessment with explanation → risk and payment history | COMPLETE (verified in a real browser against real servers) |
| Values come from backend replies only (no mock data; currencies come from `/pricing-status`) | COMPLETE (audited) |
| Types generated from OpenAPI, with a staleness check; one client with timeouts, both error formats and retries only where safe | COMPLETE |
| Internal key: held server-side by the local proxy and added only to `/risk`. Never in bundle, served modules, requests or replies (checked by E2E and by live probes of both run modes) | COMPLETE WITH DOCUMENTED LIMITATION: loopback only; not authentication; not production-secure |

## E. Verification (run on 2027-01-02, final branch state)

| Check | Python 3.13.18 | Python 3.11.18 |
|---|---|---|
| Backend test suite | 1517 passed, 9 skipped | 1517 passed, 9 skipped |
| Suite with the unofficial data copy | 1524 passed, 2 skipped | 1524 passed, 2 skipped |
| mypy `app backend` | 0 errors (62 files) | 0 errors (62 files) |
| OpenAPI export | no drift | no drift |
| Playwright E2E (12 tests), backend on this version | 12 passed | 12 passed |

| Check | Result |
|---|---|
| Strict mypy on the new and changed Backend A/B files | 0 errors in those files. Strict mode also follows imports into older modules (e.g. `reconciliation.py`, the `refs` helper in `risk_engine.py`), which have their own errors; none are in the files checked |
| ruff 0.17.8 (F, E9) on app, backend, tests, scripts | all checks passed |
| OpenAPI validation (both documents) | valid |
| Frontend: `tsc -b`, eslint, vitest, `check:api`, production build | pass; 41/41 unit tests |
| Secret scan (detect-secrets 1.5.0 on all changed files, plus token and key patterns over all tracked files) | 4 findings, all false positives: 3 example quote digests (SHA-256) and the deliberately invalid `"wrong-key"` in the 401 test. No databases, `.env` files, local data, build output or dependencies are tracked |
| Local demo, `dev` and `--built` | both start; health, proxy and risk work; key absent from replies and page; Ctrl-C leaves no processes; risk history survives a restart |

## F. Data

The **official package is still unavailable.** The demo and the data-dependent runs use the
unofficial copy from branch `upload/crossborder-iq-2026-12-29` (`8e11df9`), marked
`NOT_OFFICIAL.txt`.

**Gaps in that copy:**
- no EUR rate;
- snapshot dated 2026-12-28, age not checked;
- holiday calendars only for US/GB/DE/SG, and none configured for arrivals;
- every Priority 3 invoice already paid.

## G. Git state

| Ref | State |
|---|---|
| `fullstack/completion` | pushed with authorisation; see the final reply for the verified SHA |
| `backend/completion` | `c2128d0`, unchanged |
| `main` | `bc169d0`, unchanged |
| `integration/complete-backend` | `a4ac531`, unchanged |
| PR | none opened |
| Merges | none |

## H. Readiness verdict

| Area | Status |
|---|---|
| Backend A | COMPLETE WITH DOCUMENTED LIMITATION (Data pricing approvals, EUR rate, FX policy) |
| Backend B | COMPLETE WITH DOCUMENTED LIMITATION (approved; retention undecided; `4511114` for B to note) |
| Backend C | COMPLETE WITH DOCUMENTED LIMITATION for the approved scope. BLOCKED BY EXTERNAL OWNER: window and thresholds, transaction identity (C4), resolutions, held payments, upload authorisation |
| Unified API | COMPLETE WITH DOCUMENTED LIMITATION (two error formats kept) |
| Frontend | COMPLETE WITH DOCUMENTED LIMITATION (local demo, no login) |
| Full-stack demo | COMPLETE WITH DOCUMENTED LIMITATION (local only; unofficial synthetic data; use a distinct amount per payment) |
| Production readiness | BLOCKED BY EXTERNAL OWNER: no user authentication, authorisation or per-user isolation; official Data package; open Backend C decisions |

The application is **not production-ready and not complete**: the blockers above remain.
