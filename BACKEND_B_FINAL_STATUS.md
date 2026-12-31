# Backend B — Final pre-Phase 4A status

Date: 31 December 2026

## Scope completed

- `COMPLETED` and `credited` are treated as settled. A missing `credited_date` does not cause `SETTLEMENT_OVERDUE`; a known late credit date can still raise it.
- `RETURNED` is excluded from duplicate-payment checks and settlement-overdue checks.
- `FAILED`, `CANCELLED`, `CANCELED`, and `REJECTED` remain inactive for duplicate and settlement-overdue checks.
- `CREATED`, `INITIATED`, and `PROCESSING` remain unsettled and may be flagged overdue when the provider-specific limit is exceeded.
- Existing risk scoring weights, public service/API interfaces, assessment history, and `rules-1.1.0` label are unchanged.

## Files changed in this final package

- `backend/risk_engine.py` — settlement check now also excludes `RETURNED`.
- `tests/test_risk_engine.py` — regression test for returned payments not being flagged overdue.
- `docs/risk_engine.md` — documents lifecycle behaviour.

The prior uploaded package already contained the `COMPLETED` and duplicate-check `RETURNED` fixes. This final patch adds the remaining `RETURNED` settlement correction and documentation.

## Verification

- Backend B test suite: 212 passed.
- The package was re-extracted and tested from a fresh directory.
- No Backend C code or contract assumptions were introduced.
- No Phase 4A integration was implemented.
- No merge or GitHub push was performed.

## Remaining external blocker

Backend C's verified Phase 4A contract is still required before Backend B can safely consume authoritative reconciliation results. The current independent bank-matching implementation has not been changed in this package.
