# Backend B data dictionary

Source: branch `upload/crossborder-iq-2026-12-29`, folder `crossborder-iq-data/`.
All records are synthetic. Backend B only reads them. The Data team's
`DATA_DICTIONARY.md` covers the other files.

## Datasets used

| File | Demo (`07_…`) rows | Larger (`10_…`, `priority3_`) rows | Key |
|---|---|---|---|
| payments.csv | 500 | 5000 | `payment_id` |
| invoices.csv | 500 | 5000 | `invoice_id` |
| suppliers.csv / supplier_master.csv | 22 | 80 | `supplier_id` |
| bank_statement.csv | 102 | 5000 | `line_id` / `bank_line_id` |

## Fields Backend B reads

| Field | Type | Meaning |
|---|---|---|
| payment: `invoice_id`, `supplier_id` | text | Links to invoice and supplier |
| payment/invoice: `amount`, `currency` | decimal, code | In invoice currency |
| payment: `reference` | text | Matched to bank `reference` |
| payment: `sent_at_ist` | date-time, IST | Orders the history |
| payment: `beneficiary_account` | text | Account actually paid |
| payment: `total_debit_inr` | decimal | Compared with bank `debit_inr` |
| payment: `status`, `provider_id` | text | Lifecycle, route |
| payment: `mid_market_rate`, `fees_incl_gst_inr` | decimal | Fee check, scoring model |
| payment: `fx_markup_cost_inr`, `total_cost_inr` | decimal | Scoring model only |
| payment: `credited_date` | date | Settlement check, only after sending |
| bank: `description` | text | Supplier name, for matching suggestions |
| invoice: `invoice_number`, `issue_date` | text, date | Duplicate checks |
| invoice: `purpose_code` | text | Scoring model only |
| supplier: `country`, `currency` | code | Supplier checks |
| supplier: `bank_account` / `beneficiary_account` | text | Reference account (no agreed owner) |
| bank: `value_date`, `debit_inr`, `reference` | date, decimal, text | Reconciliation |

Relationships: payment → invoice (`invoice_id`), payment → supplier
(`supplier_id`), invoice → supplier (`supplier_id`), bank line → payment (by
`reference`, else suggested by amount, date and name; there is no ID link).

The statement has no currency column (assumed INR) and no beneficiary account,
so a bank line cannot confirm who was paid.

## Quality findings

| Check | Demo | Larger |
|---|---|---|
| Exact duplicate rows | 0 | 0 |
| Payments with unknown invoice or supplier | 0 | 0 |
| Payment vs invoice supplier, amount or currency mismatch | 0 | 0 |
| Payments to an account other than the supplier record | 5 | 60 |
| Cost components not adding to the total | 0 | 0 |
| Bank lines with no reference | 38 | 33 |
| Bank references matching no payment | 0 | 57 |
| Largest amount difference on reference matches | 0.20% | 0.10% |
| Missing `credited_date` | 0 | 32 |

- Demo invoice numbers: 498 distinct for 500 invoices.
- `bank_statement_answer_key.csv`, `planted_problems.csv` and
  `priority3_anomaly_labels.csv` are labels, never engine inputs.
- In `generate_priority3_data.py` the `new_country` label appears to change no
  data, so it cannot be detected. See `risk_evaluation.md`.
