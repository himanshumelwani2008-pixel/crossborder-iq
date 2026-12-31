# Backend completion report

Branch `integration/complete-backend` was pushed to GitHub on 1 January 2027 at commit
`9e472f2828a3efad5eff5a0fa2e6a684a4af81a2`. This report was updated afterwards in a
documentation-only commit. **No pull request was created and nothing was merged.**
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
| Same, with the 2 local data folders | 1110 passed, 6 skipped |
| Fresh clone, separate virtual environment | 1108 passed, 8 skipped; server start checked before the last fix |
| End to end, two real servers | passed (part of the suite) |
| Priority 3 run, 5,000 lines | 4910 matched, 90 review, 0 unmatched; kept after restart |
| Offline CSV vs HTTP risk result | 196 payments (all 90 in review plus random ones), no difference |
| `mypy app backend` (not strict) | 7 errors, all in `risk_anomaly.py` (optional scorer), guarded at runtime; B's original ZIP has 15 |
| Lint | none configured |

## Synthetic evaluation of risk rules (`risk_evaluate`, monitoring stage)
| Data set | Former B matcher | Now (C rules) |
|---|---|---|
| Demo: precision / recall / false alarms | 0.933 / 1.00 / 1 | **0.304** / 1.00 / **32** |
| Priority 3: precision / recall / false alarms | 0.852 / 0.750 / 52 | 0.852 / 0.748 / 52 |

The evaluation script's `bank_matching` section still scores the old offline matcher.

**Known limitation: tolerance.** The demo answer key marks 33 lines with gaps of 0.10% to 0.20%
as correct matches, which C flags. The Data team's own script uses 0.1%, as C does, so the rule is
kept until Data and the Backend C owner confirm otherwise. See `backend_c.md`.

## Needs approval or confirmation
- Merge of PR #3 (included in the branch).
- Data: approval for USD, EUR, JPY, GBP, SGD pricing; a fresh FX file; an AED source;
  `retrieved_at` or `fetched_at`; Priority 3 provider equivalence.
- Data and Backend C owner: confirm the tolerance and date window; Backend B owner's review of the changes to B.

## Limitations
- The current FX file is stale, so no live quote or new payment succeeds until it is replaced.
- Without `CBIQ_DEMO_MODE=1` only AUD and CAD can be quoted.
- The duplicate-invoice check in `POST /payments` covers only API-created payments, so an
  invoice already paid in Priority 3 can be recorded again. B flags it afterwards
  (`MULTIPLE_PAYMENTS_FOR_INVOICE`).
- No authentication beyond the internal account key. Accounts stored unencrypted.
- Arrival estimator has no endpoint. Anomaly model was not exercised.
- Risk assessments and mock statuses are lost on restart. B fetches all payments per assessment.
- Official Data package checksum never verified.

## Branches and commits
`git log f48a861..integration/complete-backend` lists them. Teammate branches are untouched.
Backend B's files are imported unchanged in one commit, so its modifications show separately.
