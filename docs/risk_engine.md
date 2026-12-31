# Risk Engine: Backend B

> Hackathon prototype using synthetic data. A flag means "a person should
> review this". It does not prove fraud, and a low score does not prove safety.

> **Bank matching changed (January 2027).** Bank factors now come from Backend C's
> reconciliation; see [backend_b_integration.md](backend_b_integration.md), which replaces
> any description of B's own line matching below. `risk_reconciliation.py` serves only the
> offline evaluation script.

## Architecture

```
Backend C (payments)     Data team files (suppliers, invoices, bank lines)
        |                              |
  risk_sources.PaymentService   risk_sources.ReferenceData      (read only)
        +--------------+---------------+
                 risk_service.RiskService ---- risk_anomaly (optional /score)
                       |             |
          risk_engine.evaluate   risk_history.AssessmentRepository
                       |
                 risk_api (FastAPI routes)
```

| File in `backend/` | Job |
|---|---|
| `risk_rules.py`, `risk_models.py` | The four basic checks and shared types |
| `risk_scoring.py` | Scores those four checks on their own; supplies the level thresholds |
| `risk_records.py` | Read-only payment, supplier and bank-line records |
| `risk_engine.py` | All factors and the score. No storage or network |
| `risk_history.py` | Storage interface and in-memory version |
| `risk_sources.py` | Backend C interface, CSV loader |
| `risk_reconciliation.py` | Offline evaluation matching only |
| `risk_anomaly.py` | Data team scoring client |
| `risk_service.py` | Gathers inputs, runs the engine, saves the result |
| `risk_api.py` | HTTP API |
| `risk_evaluate.py` | Measures the rules on the planted problems |

**Storage.** Only assessments are stored. A database adapter needs the five
methods of `AssessmentRepository`; the engine does not change. The current
in-memory version loses everything on restart.

## Scoring

1. Each factor has a weight and belongs to a group (one underlying anomaly).
2. Only the largest weight in a group counts.
3. Group values are added and capped at 100.
4. `MODEL_REVIEW_FLAG` counts only when no rule added points.
5. If a key check could not run because **data is unavailable** (service down,
   no account, no invoice), the score is at least 30.
6. **Too little history** adds nothing. It is reported in
   `insufficient_history` and lowers `data_confidence`. Set
   `history_gaps_raise_score=True` to make it lift the score too.

`data_confidence`: `HIGH` when all key checks ran; `MEDIUM` when one lacked
history; `LOW` when more than one did or data was unavailable. Missing
documents do not affect it (they set `assessment_status` to `INCOMPLETE`).

| Score | Level | Recommendation |
|---|---|---|
| 0 to 29 | LOW | CONTINUE_STANDARD_CHECKS |
| 30 to 59 | MEDIUM | REVIEW_REQUIRED |
| 60 to 79 | HIGH | MANUAL_REVIEW_BEFORE_PAYMENT |
| 80 to 100 | CRITICAL | MANUAL_REVIEW_BEFORE_PAYMENT |

Weights and thresholds are team assumptions, not validated on real data.
Change them with `EngineSettings(weights=..., scoring=ScoringSettings(...),
floor_checks=...)`.

## Risk factors

| Code | Category | Group | Weight |
|---|---|---|---|
| `SUPPLIER_UNKNOWN` | supplier | supplier_record | 30 |
| `SUPPLIER_NEW` | supplier | supplier_new | 10 |
| `NEW_COUNTRY` | supplier | new_country | 30 |
| `SUPPLIER_CURRENCY_MISMATCH` | supplier | supplier_currency | 15 |
| `BENEFICIARY_CHANGED` | supplier | beneficiary | 60 |
| `ACCOUNT_NOT_PREVIOUSLY_PAID` | payment | beneficiary | 40 |
| `ACCOUNT_SHARED_BY_SUPPLIERS` | supplier | beneficiary | 40 |
| `INVOICE_NOT_FOUND` | invoice | invoice_record | 40 |
| `DUPLICATE_INVOICE` | invoice | duplicate | 60 |
| `CONFLICTING_INVOICE_ID` | invoice | duplicate | 60 |
| `REPEATED_AMOUNT` | invoice | duplicate | 30 |
| `UNUSUAL_INVOICE_AMOUNT` | invoice | amount_size | 30 |
| `MISSING_DOCUMENTS` | invoice | documents | 30 |
| `MULTIPLE_PAYMENTS_FOR_INVOICE` | payment | duplicate | 60 |
| `DUPLICATE_PAYMENT_REFERENCE` | payment | duplicate | 50 |
| `UNUSUAL_PAYMENT_AMOUNT` | payment | amount_size | 30 |
| `HIGH_PAYMENT_FREQUENCY` | payment | frequency | 20 |
| `FEE_OUTLIER` | payment | fee | 30 |
| `SETTLEMENT_OVERDUE` | payment | settlement | 30 |
| `SUPPLIER_ID_MISMATCH` | cross_record | linkage | 60 |
| `CURRENCY_MISMATCH` | cross_record | invoice_currency | 40 |
| `OVERPAYMENT` | cross_record | invoice_amount | 40 |
| `UNDERPAYMENT` | cross_record | invoice_amount | 15 |
| `BANK_UNMATCHED` | bank | bank_match | 10 |
| `BANK_POSSIBLE_MATCH` | bank | bank_match | 10 |
| `BANK_REFERENCE_MISMATCH` | bank | bank_match | 30 |
| `BANK_DUPLICATE_REFERENCE` | bank | duplicate_debit | 50 |
| `BANK_AMOUNT_MISMATCH` | bank | bank_amount | 40 |
| `BANK_CURRENCY_MISMATCH` | bank | bank_currency | 40 |
| `MODEL_REVIEW_FLAG` | model | model | 30 |

## Rule details

| Rule | Condition | Setting |
|---|---|---|
| Repeated amount | Same supplier, exact amount and currency within 365 days, seen once before (twice or more = a regular charge) | `repeated_amount_days`, `recurring_min_earlier` |
| Fee outlier | Fee rate above 2.5 x the median of at least 5 payments, same provider, half to double the size | `fee_multiplier`, `fee_size_band` |
| Settlement overdue | Days taken or waiting above twice the provider's 90th percentile (at least 5 days; needs 20 settled payments). After sending only | `settlement_*` |
| Reference mismatch | Exactly one bank line that no payment claims matches the amount and date but has another reference | `bank_amount_tolerance`, `bank_date_tolerance_days` |
| Unusual amount | Above 3 x the median, at least 5 past records | `rules` |

Also: 4 or more payments to one supplier within 1 day; new country only after
20 earlier payments.

## Payment lifecycle handling

- `COMPLETED` and `credited` are treated as settled, including when
  `credited_date` is unavailable. Without a credit date, settlement duration
  is unknown and no overdue signal is raised.
- `RETURNED` is excluded from duplicate-payment and settlement-overdue checks,
  so a legitimate retry is not penalised as a duplicate or as an unsettled
  payment.
- `FAILED`, `CANCELLED`, `CANCELED` and `REJECTED` remain inactive for
  duplicate-payment and settlement-overdue checks.
- `CREATED`, `INITIATED` and `PROCESSING` are not settled and may be flagged
  overdue when the provider-specific settlement limit is exceeded.

## History used

Only payments sent before the one assessed, and invoices dated earlier or
already paid. Planted labels and outcome fields are never inputs.

## Limits

- Document contents are not read, and the datasets contain no document list.
- Fee and settlement rules only raise signals; fees are not recalculated
  (Backend A) and payment status is never changed (Backend C).
- Settlement days are calendar days; holidays are not considered.
- With live data, "today" is the server's UTC date.
- Bank statements have no currency column, so currency is assumed to be INR.
- `unmatched_bank_lines` is a function only; it has no API route.
- Each assessment scans all history, which is fine for a demo, not for scale.

## Examples

Real output on `07_synthetic_demo_data`:

| Payment | Result | Main factor |
|---|---|---|
| PAY0499 | 60, HIGH | `BENEFICIARY_CHANGED` |
| PAY0441 | 60, HIGH | `DUPLICATE_INVOICE` |

A changed account (60) plus an unusual amount (30) gives 90, CRITICAL.
