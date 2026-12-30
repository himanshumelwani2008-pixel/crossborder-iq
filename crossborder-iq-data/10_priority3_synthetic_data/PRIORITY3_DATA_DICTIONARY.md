# Priority 3 synthetic-data dictionary

All `priority3_*` datasets are fabricated and generated locally with a fixed random seed. They are not bank records, customer records, real account numbers, real payment-provider quotes, or evidence of actual fraud.

| File | Grain | Purpose |
|---|---|---|
| `priority3_payments.csv` | One row/payment | Payment lifecycle, provider route, FX and cost components, status |
| `priority3_invoices.csv` | One row/invoice | Invoice/payment join, invoice amount/currency, RBI-purpose-code-like demo values |
| `priority3_bank_statement.csv` | One row/bank line | Statement reconciliation fixture |
| `priority3_supplier_master.csv` | One row/supplier | Synthetic supplier master and beneficiary reference |
| `priority3_anomaly_labels.csv` | One row/payment | Ground-truth planted anomaly label; keep out of model input |
| `priority3_holdout_scored.csv` | One row/holdout payment | Baseline predictions and transparent rule reasons |
| `priority3_baseline_metrics.json` | One evaluation | Holdout metrics and limitations |

## Key fields
- `payment_id`, `invoice_id`, `supplier_id`: synthetic primary/foreign keys.
- `provider_id`: BANK or hypothetical provider identifiers. These do not describe real products.
- `reference`: synthetic payment reference; deliberately malformed in selected scenarios.
- `amount`, `currency`, `mid_market_rate`: amount in invoice currency and synthetic INR-per-currency-unit rate.
- `fx_markup_cost_inr`, `fees_incl_gst_inr`, `total_cost_inr`, `total_debit_inr`: fabricated cost components.
- `beneficiary_account`: visibly synthetic token, not a real bank account.
- `status`, `credited_date`, `business_days_to_arrive`: lifecycle fields.
- `anomaly_type`: `none`, `duplicate`, `unusual_amount`, `new_country`, `changed_account`, `delayed_settlement`, `fee_outlier`, or `reference_mismatch`.

## Label leakage rule
`priority3_anomaly_labels.csv` is ground truth for evaluation only. Do not include `is_anomaly`, `anomaly_type`, `ground_truth_reason`, `credited_date`, or `business_days_to_arrive` as model features when predicting risk at payment initiation. Those are target/future/outcome fields.
