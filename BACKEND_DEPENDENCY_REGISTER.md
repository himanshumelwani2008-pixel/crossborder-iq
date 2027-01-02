# Backend dependency register

State on 2027-01-02 (final completion stage). `backend/completion` is on GitHub at
`c2128d0`; `fullstack/completion` is pushed with the project coordinator's authorisation
(see `FULLSTACK_COMPLETION_REPORT.md` §G).

**Approvals:** the project coordinator stated on 2027-01-02 that Backend B and Backend C
have approved their relevant changes on `fullstack/completion`. Items covered by that
statement are marked "Approved (coordinator, 2027-01-02)". The approval documents
themselves are not in the repository. Decisions that are not code changes stay open.
Every item below
needs a decision from someone other than the implementer. **No approval is recorded here
that was not given in writing.**

## Status labels

| Label | Meaning |
|---|---|
| Approved (coordinator, 2027-01-02) | built and tested; the owner's approval was reported by the project coordinator |
| Confirmed and implemented | decided, and the code follows it |
| Confirmed but not implemented | decided; code still to be written |
| Awaiting written approval | the code is ready or safe; a decision is needed |
| Not available in current dataset | the data does not exist |
| Blocked by another owner | waiting on another team's work |

## Data team

| # | Item | Current evidence | Owner | Decision required | Impact | Tests blocked | Safe fallback | Status |
|---|---|---|---|---|---|---|---|---|
| D1 | Official package `CrossBorderIQ_Updated_2026-12-29_Updated.zip` (SHA-256 `ea3452d5…`) | Never supplied. Only an unofficial copy from branch `upload/crossborder-iq-2026-12-29` (`8e11df9`) exists; it was used for test runs, labelled as not official. | Data | Provide the file and its checksum | Data-dependent tests run only against the unofficial copy | `test_route_quotes.py:618` (needs the ZIP) | Yes: tests skip; code uses only the committed `providers.json` and the configured FX file | Not available in current dataset |
| D2 | EUR rate matching the snapshot date | The repository FX snapshot has no `EUR_INR` with its `as_of` date | Data | Approve a EUR rate source and date alignment | EUR quotes return `503 FX_RATE_UNAVAILABLE` (also with the unofficial snapshot, which has no `EUR_INR` at all) | none | Yes: refused, never substituted | Awaiting written approval |
| D3 | GBP and SGD pricing | `pending_data_confirmation` in `backend/provider_configs.py` | Data | Confirm USD-fee conversion for GBP and SGD | `503 PRICING_NOT_APPROVED` | none | Yes | Awaiting written approval |
| D4 | AED, AUD and CAD pricing | `pending_written_approval` | Data | Written approval | `503 PRICING_NOT_APPROVED` | none | Yes | Awaiting written approval |
| D5 | Permanence of provider IDs and names (`BANK`, `PROV_A`, `PROV_B`, `PROV_C`) | Used as stable keys; no written guarantee | Data | Confirm that IDs are permanent | The frontend keys on `provider_id` | none | Yes: IDs unchanged | Awaiting written approval |
| D6 | Priority 3 ID and fee mapping | Priority 3 payments use their own IDs; no mapping to the provider configuration | Data | Provide the mapping, or confirm that none exists | Priority 3 fees are not repriced | none | Yes: not repriced | Awaiting written approval |
| D7 | FX freshness policy (maximum age) | None exists; `freshness_policy: "not_established"` | Data / project lead | A maximum age (then set `CBIQ_FX_MAX_AGE_HOURS`) | Stale rates are not refused | none | Yes: the date is shown and rates are never called fresh | Awaiting written approval |
| D8 | FX update frequency | None exists | Data | A frequency | Operations only | none | Yes | Awaiting written approval |
| D9 | Authoritative bank transaction identity | Only the dataset-local `payment_id` and `bank_line_id` | Data + Backend C + Backend A | The source field, normalisation, uniqueness scope, and behaviour across uploads and accounts | Duplicates are judged on content; uncertain cases go to review | C2 identity tests cannot be written | Yes: review, never a confirmed duplicate | Not available in current dataset |
| D10 | Paying-account identity and uniqueness | No such field exists | Data | A field and guarantees | As for D9 | as for D9 | Yes | Not available in current dataset |
| D11 | Original D9 fixtures and expected classifications | Not found in the repository or the unofficial copy | Data | Supply them | Matching cannot be scored against an answer key beyond the demo set | none | — | Not available in current dataset |

## Backend B owner

| # | Item | Evidence | Decision required | Impact | Safe interim | Status |
|---|---|---|---|---|---|---|
| B1 | Remove the 3 strict xfail markers in `tests/test_risk_c_dependencies.py` | On `backend/completion` all three XPASS for the correct reason: L1 stays confirmed; 409 `DUPLICATE_PAYMENT`; both debits go to review with `REFERENCE_DUPLICATE` | Approve removing the markers (keeping the tests) | None now | Markers removed, tests kept (2027-01-02) | Confirmed and implemented |
| B2 | Review commit `cf219f8` (typing fixes in `risk_anomaly.py`, unused import) | mypy: 7 errors → 0; old and new `build_features` identical on 23,328 input combinations | — | None on behaviour | — | Approved (coordinator, 2027-01-02) |
| B3 | Persistent risk history | `fullstack/completion` `496a1d8`: `backend/risk_history_sqlite.py` (`CBIQ_RISK_DB_PATH`), append-only, shared by worker processes, survives restart; paged history with `X-Total-Count` | **Retention is still undecided** (nothing is deleted) | In memory when the variable is unset | Tested (43 tests + real 2-worker HTTP test) | Approved (coordinator, 2027-01-02); retention open |
| B4 | Declare the fields' allowed values in the schema (`risk_level`, `recommendation`, `severity`, `assessment_status`, `data_confidence`) | `496a1d8`: enum/Literal types in `AssessmentOut`, `FactorOut`, `ExplanationOut`; values unchanged | — | — | — | Approved (coordinator, 2027-01-02) |
| B5 | Document `POST /risk/assessments` 422 `{"detail": "<text>"}` in Backend B's own OpenAPI | `496a1d8`: documented in B's own responses (anyOf validation list / `ProblemDetail`) | — | — | — | Approved (coordinator, 2027-01-02) |
| B6 | One error-body format for mounted routes | B uses `{"detail"}`; the main application uses `{"error": {code, message}}` | Whether to unify | **Not changed** (callers not broken); the frontend client reads both | Both documented | Awaiting written approval |
| B7 | Idempotency of repeated assessments | `496a1d8`: optional `Idempotency-Key`: same key+body replays (`Idempotent-Replayed: true`), other body `409`, no key or a new key = intentional reassessment; concurrent retries keep one record | — | — | Tested. Follow-up `4511114` (after the approval, for B to note): a save under a key taken over after 60 s or released is refused with 409, so one key never names two assessments | Approved (coordinator, 2027-01-02) |
| B8 | Duplicate 0-point `BANK_DUPLICATE_REFERENCE` entry on a second candidate | Deliberate engine design: only the highest weight per factor group counts; the second line is listed with 0 points so its evidence stays visible | Whether to collapse it | Cosmetic; score unaffected (pinned: `[50, 0]`, score 50) | Documented | Awaiting written approval |
| B9 | Engine reads `candidates` beside a `confirmed` debit (needed by C4 Option A) | `608bae0`: `_check_bank` no longer returns early when candidates exist; keeps the unresolved floor; adds a warning. Scores equal the earlier ones in every pinned case | — | Without it, doubtful rows beside a confirmation would score 0 | Tested; scores unchanged in every pinned case | Approved (coordinator, 2027-01-02) |

## Backend C owner

| # | Item | Evidence | Decision required | Impact | Safe interim | Status |
|---|---|---|---|---|---|---|
| C1 | Date window: code says **0–5 days**; the completion brief says **0–7 days approved** | `Settings.max_days_after_initiation = 5` since `9e03fd2`; docs call it provisional; no 0–7 approval found | Confirm which is approved | Days +6 and +7 with a valid reference go to review instead of matched | Conservative: never confirms outside 0–5 | Awaiting written approval |
| C2 | The rest of the matching rules (INR 1 or 0.1%, reference required) | Provisional (`thresholds_are_provisional: true`) | Approve | — | Tested as they stand (`test_backend_c_matching_contract.py`) | Awaiting written approval |
| C3 | Commits reported as `f789edb`, `6d1d007` and `dca2a27`, and branches `backend-c/completion` and `backend-c/priority-4-matching` | Still **do not exist** on GitHub. Option A and upload idempotency were implemented here instead (C4, C10) and approved | Confirm they were withdrawn | None now | — | Superseded |
| C4 | Invalid later evidence should keep the confirmation ("Option A"); blank or wrong references alone should not withdraw it | **`b9eae08` does the opposite** (probe on `backend/completion`). After a confirmed L1, each of these later rows removes the confirmation, and L1 is shown for review as `POSSIBLE_REPEAT_UPLOAD`: a row with the reference and an invalid amount (`AMOUNT_INVALID`), an invalid date (`DATE_INVALID`) or a non-INR currency (`CURRENCY_NOT_INR`); a blank reference on day +1 (`REFERENCE_MISSING`); a wrong reference with the same amount on day +1 (`REFERENCE_NOT_ON_PAYMENT`). A blank reference on day +6 (outside the window) leaves it confirmed. | Choose the policy (and get Backend B's decision on the current result), then implement it in Backend C | **`fullstack/completion` `608bae0` implements Option A for owner review**: such rows keep the confirmation and are listed in `candidates` with their own codes; proof of a second debit still removes it. 10 existing C tests were updated to the new rule with the same checks; new tests cover repeat upload, two distinct debits and the same debit twice | Backend B keeps the floor (B9) | Approved (coordinator, 2027-01-02) |
| C5 | `LINE_ALREADY_USED` ignores the reference, so distinct references with the same amount, date and description go to review | Reproduced on `b9eae08` | Policy (needs D9) | Extra reviews; never a confirmed duplicate | Review | Awaiting written approval |
| C6 | Conflict-resolution endpoint `POST /payments/{payment_id}/reconciliation/resolutions` | Not implemented; contract **proposal** in `docs/backend_c_decision_proposals.md` | Contract: fields, decisions, authorisation, errors | No way to resolve a review in the API | Reviews stay open | Awaiting written approval |
| C7 | Held-payment release workflow | None | Who may release, reject or reverse; evidence; audit | — | Nothing is released automatically | Awaiting written approval |
| C8 | Re-evaluating historical runs | Older runs are indexed once at upgrade; no versioned re-evaluation | Policy and data retention | — | Previous results are never overwritten | Awaiting written approval |
| C9 | Upload authorisation (`POST /reconciliation-runs`, `POST /reconcile`) | No access control | Who may upload; the mechanism (with the project lead) | Anyone who reaches the server can upload | Local or private deployment only | Awaiting written approval |
| C10 | `Idempotency-Key` on uploads (`409 IDEMPOTENCY_KEY_REUSED`) | `608bae0` implements the earlier brief's contract (replay, 409, one run under concurrency incl. 2 workers, key persisted) | Key retention (kept with the run) | Without a key, retries create new runs | Tested | Approved (coordinator, 2027-01-02); retention open |
| C11 | `503 DATA_ERROR` as a sixth Priority 3 error | Produced by `POST /payments` for unreadable files | Confirm it as part of the contract | Clients treat it as a 503 | Documented | Awaiting written approval |
| C12 | Review commit `5d7f188` (unused import in a C test) | Lint only | — | None | — | Approved (coordinator, 2027-01-02) |
| C13 | Merge into `integration/complete-backend` or `main` | All work is on `fullstack/completion` | A PR and merge authorisation (not given) | Integration branch lacks this work | — | Awaiting written approval |

## Project lead / security owner

| # | Item | Decision required | Impact | Safe interim | Status |
|---|---|---|---|---|---|
| P1 | User authentication | Choose a mechanism (users, sessions or tokens) | Nothing user-facing is protected | Local or private deployment; no credentials in the browser | Awaiting written approval |
| P2 | Authorisation and tenant isolation (payments, invoices, suppliers, history, uploads, resolutions, releases) | Ownership model | Any caller sees every record | Same as P1 | Awaiting written approval |
| P3 | Risk routes from a browser | Approve the local demo proxy (`frontend/server/proxy.mjs`, loopback only) for demos; a real design needs P1/P2 | Without it the frontend cannot call `/risk` | Proxy holds the key server-side; not public; not authentication | Implemented for owner review (local demo only) |
| P4 | Production frontend origin(s) | Values for `CBIQ_CORS_ORIGINS` | — | CORS off by default | Awaiting written approval |
| P5 | Performance requirements | Targets, if any | — | Measurements only | Awaiting written approval |
| P6 | Push and merge | `backend/completion` (`c2128d0`), `backend-a/final-integration` (`01062da`) and `fullstack/completion` were pushed with authorisation; none is merged | Open a PR and merge (not authorised) | — | Pushed; not merged; no PR | Awaiting written approval |
