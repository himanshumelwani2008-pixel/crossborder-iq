# Backend completion report

> **Corrected by the integration review of 1 January 2027**
> ([integration_review_2027-01-01.md](integration_review_2027-01-01.md)). AED, AUD and CAD
> were never Data-approved and are disabled again; USD and JPY are quoted without a demo
> switch; the 72-hour FX rule was not a Data rule and is removed; payments now use the saved
> quote. Statements below that contradicted this have been corrected in place; the test
> numbers in "Results actually run" are from before the review.

> **Backend B V2 and completion patches (1 January 2027).** Backend B's two patches are
> applied unchanged, in their required order, as local commits `42da9a8`
> (`BACKEND_B_V2_ONLY.patch`) and `3f0892c` (`BACKEND_B_COMPLETION_ONLY.patch`). Backend B's
> owner approved their interface and scoring changes in writing; Backend A verified them
> independently (see "Backend B risk engine after the V2 and completion patches" below).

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

The "Now (C rules)" column is from before the Backend B patches. The next section has the
results with them.

**Tolerance.** The demo answer key marks 33 lines with gaps of 0.10% to 0.20% as correct
matches. Backend C still marks gaps above 0.1% (the Data team script's value) as
`needs_review`; that is unchanged. Backend B now scores an amount gap as a risk only above its
own 0.25%, as its owner decided. 0.25% appears in no Data file. See `backend_c.md`.

## Backend B risk engine after the V2 and completion patches
Verified by Backend A on scratch copies of `ea5824f` with both patches applied, A then B.
Patch B does not apply without Patch A. Production code (`backend/`, `app/`) is byte-identical
to the implementation reviewed earlier in `yesh2.zip`.

| Check | Result |
|---|---|
| Full suite, Python 3.11 and 3.13 | 1207 passed, 8 skipped, 3 expected failures (each) |
| Same, with the reference data folders | 1214 passed, 1 skipped, 3 expected failures |
| Backend B tests (`tests/test_risk_*.py`) | 265 passed, 3 expected failures |
| End to end, two real servers | 2 passed |
| `mypy app backend` | 7 errors, all in `risk_anomaly.py`, as before |
| `git diff --check` | clean |

The 3 expected failures are strict tests that reproduce open Backend C defects (see below).
The 1 remaining skip needs the official Data ZIP.

| `risk_evaluate`, reference archive | Pre-payment TP / FP | Monitoring TP / FP | Monitoring precision / recall |
|---|---|---|---|
| Demo | 14 / 1 | 14 / 1 | 0.933 / 1.00 |
| Priority 3 | 188 / 52 | 299 / 52 | 0.852 / 0.748 |

Behaviour now:
- `BANK_AMOUNT_MISMATCH` (weight 40) only for a gap above `bank_amount_tolerance` (0.25%, at
  least INR 1), or an unreadable gap or estimate. Exactly 0.25% is not scored. Weights and
  configuration defaults are unchanged.
- Every Backend C problem code is copied into the warnings.
- Unresolved reconciliation in monitoring (a small gap with another problem, a review with
  only status, date or invalid-data problems, or a settled payment with no result) is listed
  as not run and scores at least 30. This is a minimum, not an addition.
- Backend B no longer matches bank lines. `unmatched_bank_lines`, `match_statement`,
  `BankIndex`, `MatchResult`, `amount_close`, `name_in_description` and the evaluator's
  `bank_matching` section are removed; `from_view` takes the payment ID; `PaymentData` has an
  optional `pricing_approval`. No Backend A or Backend C file changed.
- Payments priced from unconfirmed demo quotes skip the fee check and the anomaly model.

Original Backend B found 300 Priority 3 cases; 299 now. The difference is `P3PAY000772` (10
points instead of 30): Backend C returns both of its bank lines as `ambiguous` because the
planted duplicate `P3PAY002493` fits equally. It is a Backend C question, not a Backend B
defect, and is still open.

## Needs approval or confirmation
- Merge of PR #3 (included in the branch).
- Data: explicit pricing approval for every currency (none has it); confirmation for GBP and
  SGD; written approval for AED, AUD, CAD; a same-date EUR rate; a freshness policy; an AED source;
  `retrieved_at` or `fetched_at`; Priority 3 provider equivalence.
- Data and Backend C owner: confirm the tolerance and date window.
- Backend B owner: correct `BACKEND_B_FINAL_STATUS.md`, which still calls the 30-point floor
  "not yet approved". Requested; not changed by Backend A, because B's patches are kept as
  submitted.
- Backend C owner, from `backend_c_handoff.md` (three have strict expected-failure tests):
  a later statement hides an earlier confirmed match; an invoice already paid in Priority 3 can
  be recorded again; a second debit in a later statement stays confirmed; the risk routes are
  not mounted in `app/main.py`. Also confirm `P3PAY000772` (the handoff calls it correctly
  left for review).
- Data: the official package, to re-run every figure above; whether 0.25% should stay as the
  risk threshold; the anomaly model, which has not been loaded.

## Limitations
- No maximum FX age is established, so the 2026-12-28 file is used and quotes show its date.
- USD and JPY can be quoted (project-supported, not Data-approved); EUR needs a same-date
  rate; GBP, SGD, AED, AUD and CAD are refused.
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
Backend B's two patches are separate commits, `42da9a8` then `3f0892c`, each applied unchanged.
