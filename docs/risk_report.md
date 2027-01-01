# Backend B audit and implementation report (31 December 2026)

## Repository audit

- `main`: Backend A (cost engine, arrival estimator). No Backend B or C code.
- `upload/crossborder-iq-2026-12-29` (unmerged): datasets, a FastAPI app with
  `/score`, and an SQLite cache. No payment or supplier database.
- Backend C's in-memory payment store is not in the repository.

## Evaluation

See [risk_evaluation.md](risk_evaluation.md) for before-and-after figures.

## Known issues

- Rules were designed with sight of the labelled data.
- A new supplier with no other evidence scores LOW; check `data_confidence`.
- Bank matching belongs to Backend C. B applies 0.25% only when scoring an amount gap.
- History is lost on restart; the API has no authentication.
- `mypy` reports type-narrowing errors in some Backend B files.
- The scoring client was run against the Data team's app code with the model
  replaced by a stand-in. The real model was not loaded.

## Needs confirmation

**Backend C:** direct Python calls or HTTP; endpoints and authentication;
payment status values; where documents come from.

**Data team:** merge plan for the data branch; how to run `/score`; the
`new_country` fix (see the evaluation); whether market-driver and compliance files (listed for
Backend B in their README) are expected to be used.

**Team:** owner of supplier records and verified accounts; weights; whether
"amount not checked" should lift a payment to review.
