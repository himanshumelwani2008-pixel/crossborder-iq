# Backend completion audit (starting state)

Records the state on 1 January 2027 before this work. Written up after implementation from
the baseline captured at the start.

## Sources
| Part | Where it was | Tests run then |
|---|---|---|
| `main` `bc169d0` | A's cost engine and arrival estimator | 287 passed |
| Backend A | PR #3, `f48a861`, not merged | 677 passed, 6 skipped |
| Backend C | `backend-c/tracking-reconciliation` `c96c770` | 358 passed |
| Backend C, local, never committed | quote and payment read APIs | 412 passed, 45 skipped |
| Backend B | ZIP only, on no branch | 212 passed |
| Data | `upload/crossborder-iq-2026-12-29` | not a code baseline |
| A + C combined | starting point of `integration/complete-backend` | 838 passed, 7 failed, 8 skipped |

The 7 failures were C's quote tests against PR #3's newer approval gate.

## Gaps and mismatches found
| Owner | Problem |
|---|---|
| A | No FX base, convention or freshness checks. (The original entry also said "AED/AUD/CAD approval not reflected": no such approval exists; see the integration review.) |
| C | `pricing_not_approved` reported as `FX_RATE_UNAVAILABLE`; USD/JPY not marked unconfirmed |
| C | no payment creation; reconciliation not saved; prose-only reasons; bank currency ignored |
| B | could not read C's paged list or mock records; lost `total_debit_inr`; matched banks itself |
| B | the same payment scored 10 LOW from CSV and 30 MEDIUM through C's API |

## Blockers outside the code
Official Data ZIP not available; no FX freshness policy established; Priority 3 provider
equivalence unconfirmed; PR #3 unmerged.

## Order used
A rules, then C, then B, then integration tests, then documentation.
