# Backend completion report

Branch `integration/complete-backend`, local only. **Nothing was pushed or merged.**
Synthetic prototype; not production ready.

## What works
Quote, payment record, status tracking, saved reconciliation and risk assessment run end to
end across two server processes. Architecture and ownership:
[backend_architecture.md](backend_architecture.md). APIs: [backend_c.md](backend_c.md),
[backend_a_integration.md](backend_a_integration.md), [backend_b_integration.md](backend_b_integration.md),
`risk_api.md`. Data rules: [data_contract.md](data_contract.md).

## Results actually run
| Check | Result |
|---|---|
| Full suite | 1108 passed, 8 skipped (6 need the official Data ZIP; 2 need local data folders) |
| Same, with the 2 local data folders, before the last fix added one test | 1109 passed, 6 skipped |
| Fresh clone, new virtual environment, before the last fix | 1107 passed, 8 skipped; server started |
| End to end, two real servers | passed (part of the suite) |
| Priority 3 run, 5,000 lines | 4910 matched, 90 review, 0 unmatched; kept after restart |
| Offline CSV vs HTTP risk result | 16 sampled payments, no difference |
| `mypy app backend` (not strict) | 13 errors, all in Backend B code; its original ZIP has 15 |
| Lint | none configured |

## Synthetic evaluation of risk rules (`risk_evaluate`, monitoring stage)
| Data set | Former B matcher | Now (C rules) |
|---|---|---|
| Demo: precision / recall / false alarms | 0.933 / 1.00 / 1 | **0.304** / 1.00 / **32** |
| Priority 3: precision / recall / false alarms | 0.852 / 0.750 / 52 | 0.852 / 0.748 / 52 |

The evaluation script's `bank_matching` section still scores the old offline matcher.

**Open decision.** The demo answer key marks 33 lines with gaps of 0.10% to 0.20% as correct
matches; C's tolerance is 0.1%. A trial run at 0.25% restored the demo to 0.933 / 1 false alarm
and left Priority 3 unchanged. The tolerance was not changed.

## Needs approval or confirmation
- Push of this branch; merge of PR #3 (included in the branch).
- Data: approval for USD, EUR, JPY, GBP, SGD pricing; a fresh FX file; an AED source;
  `retrieved_at` or `fetched_at`; Priority 3 provider equivalence.
- Team: the tolerance above; Backend B owner's review of the changes to B.

## Limitations
- The current FX file is stale, so no live quote or new payment succeeds until it is replaced.
- Without `CBIQ_DEMO_MODE=1` only AUD and CAD can be quoted.
- No authentication beyond the internal account key. Accounts stored unencrypted.
- Arrival estimator has no endpoint. Anomaly model was not exercised.
- Risk assessments and mock statuses are lost on restart. B fetches all payments per assessment.
- Official Data package checksum never verified.

## Branches and commits
`git log f48a861..integration/complete-backend` lists them. Teammate branches are untouched.
Backend B's files are imported unchanged in one commit, so its modifications show separately.
