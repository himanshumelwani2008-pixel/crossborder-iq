# Data dictionary

Dates are YYYY-MM-DD. Rates are rupees per one unit of foreign currency.

## 01_fx_rates/fx_inr_per_unit_daily.csv

| Column | Type | Example | Meaning |
|---|---|---|---|
| date | text | 2022-10-19 |  |
| USD | decimal | 83.04 |  |
| EUR | decimal | 81.196832 |  |
| GBP | decimal | 93.33693 |  |
| SGD | decimal | 58.285955 |  |
| JPY | decimal | 0.554858 |  |
| CNY | decimal | 11.489132 |  |
| AUD | decimal | 52.157528 |  |
| CAD | decimal | 60.239391 |  |
| CHF | decimal | 82.766869 |  |
| HKD | decimal | 10.578344 |  |
| THB | decimal | 2.167015 |  |
| MYR | decimal | 17.59322 |  |
| KRW | decimal | 0.058066 |  |

## 01_fx_rates/usd_inr_fed_h10_daily.csv

| Column | Type | Example | Meaning |
|---|---|---|---|
| date | text | 2007-12-11 |  |
| usd_inr_fed | decimal | 39.31 |  |

## 02_market_drivers/events.csv

| Column | Type | Example | Meaning |
|---|---|---|---|
| date | text | 2027-11-17 |  |
| actor | text | US Federal Reserve |  |
| event | text | FOMC meeting ends |  |
| detail | text | Scheduled meeting |  |
| source_url | text | https://www.federalreserve.gov/monetarypolicy/fomccalendars. |  |
| source_quality | text | official | official, news report or unverified |

## 02_market_drivers/india_policy_uncertainty_monthly.csv

| Column | Type | Example | Meaning |
|---|---|---|---|
| month | text | 2026-11 |  |
| india_policy_uncertainty_index | decimal | 133.269 |  |

## 02_market_drivers/market_drivers_daily.csv

| Column | Type | Example | Meaning |
|---|---|---|---|
| date | text | 2022-10-19 |  |
| usd_inr | decimal | 83.04 |  |
| eur_inr | decimal | 81.196832 |  |
| brent_usd_per_barrel | decimal | 91.34 |  |
| usd_broad_index | decimal | 128.3968 |  |
| vix_close | decimal | 30.76 |  |
| us_treasury_2y_pct | decimal | 4.55 |  |
| us_treasury_10y_pct | decimal | 4.14 |  |

## 03_payment_costs/worldbank_rpw_india_corridors.csv

| Column | Type | Example | Meaning |
|---|---|---|---|
| id | integer | 35428 |  |
| period | text | 2014_2Q |  |
| survey_date | text | 2014-05-18 |  |
| from_code | text | SAU |  |
| from_country | text | Saudi Arabia |  |
| to_code | text | IND |  |
| to_country | text | India |  |
| firm | text | Enjaz Bank |  |
| firm_type | text | Bank |  |
| payment_instrument | text | Account to account |  |
| access_point | text | at Branch,Call Center |  |
| speed | text | 2 days |  |
| interbank_rate | decimal | 15.85 |  |
| fx_rate_disclosed | text | yes |  |
| send200_currency | text | SAR |  |
| send200_amount_local | decimal | 750.0 |  |
| send200_amount_usd | decimal | 200.0 |  |
| send200_fee_local | decimal | 19.0 |  |
| send200_provider_rate | decimal | 15.38 |  |
| send200_fx_margin_pct | decimal | 2.97 | Provider rate versus interbank rate |
| send200_total_cost_pct | decimal | 5.5 |  |
| send500_currency | text | SAR |  |
| send500_amount_local | decimal | 1870.0 |  |
| send500_amount_usd | decimal | 500.0 |  |
| send500_fee_local | decimal | 19.0 |  |
| send500_provider_rate | decimal | 15.38 |  |
| send500_fx_margin_pct | decimal | 2.97 | Provider rate versus interbank rate |
| send500_total_cost_pct | decimal | 3.98 |  |

## 03_payment_costs/worldbank_rpw_india_summary.csv

| Column | Type | Example | Meaning |
|---|---|---|---|
| period | text | 2023_2Q |  |
| from_country | text | Qatar |  |
| to_country | text | India |  |
| firm_type | text | Bank |  |
| services | integer | 3 |  |
| median_cost_pct_send200 | decimal | 3.68 |  |
| median_cost_pct_send500 | decimal | 2.7 |  |
| median_fx_margin_pct_send500 | decimal | 1.88 |  |

## 03_payment_costs/worldbank_rpw_sent_from_india.csv

| Column | Type | Example | Meaning |
|---|---|---|---|
| id | integer | 1212252907 |  |
| period | text | 2025_3Q |  |
| survey_date | text | 2025-08-22 |  |
| from_code | text | IND |  |
| from_country | text | India |  |
| to_code | text | NPL |  |
| to_country | text | Nepal |  |
| firm | text | State Bank of India |  |
| firm_type | text | Bank |  |
| payment_instrument | text | Bank account transfer |  |
| access_point | text | Bank branch |  |
| speed | text | Next day |  |
| interbank_rate | decimal | 0.011425633408552 |  |
| fx_rate_disclosed | text | Yes |  |
| send200_currency | text | INR |  |
| send200_amount_local | decimal | 13300.0 |  |
| send200_amount_usd | decimal | 200.0 |  |
| send200_fee_local | decimal | 1036.04 |  |
| send200_provider_rate | decimal | 0.0114 |  |
| send200_fx_margin_pct | decimal | 0.22 | Provider rate versus interbank rate |
| send200_total_cost_pct | decimal | 8.01 |  |
| send500_currency | text | INR |  |
| send500_amount_local | decimal | 33300.0 |  |
| send500_amount_usd | decimal | 500.0 |  |
| send500_fee_local | decimal | 1036.04 |  |
| send500_provider_rate | decimal | 0.0114 |  |
| send500_fx_margin_pct | decimal | 0.22 | Provider rate versus interbank rate |
| send500_total_cost_pct | decimal | 3.33 |  |

## 04_india_trade/worldbank_india_trade_indicators.csv

| Column | Type | Example | Meaning |
|---|---|---|---|
| year | integer | 2025 |  |
| indicator_code | text | PA.NUS.FCRF |  |
| indicator | text | Official exchange rate (LCU per US$, period average) |  |
| value | decimal | 87.1584483507393 |  |

## 05_calendars/public_holidays_us_gb_de_sg_2024_2027.csv

| Column | Type | Example | Meaning |
|---|---|---|---|
| date | text | 2027-12-24 |  |
| country | text | US |  |
| holiday | text | Christmas Day |  |
| nationwide | true/false | True |  |
| regions | text | US-AK;US-AL;US-CA;US-HI;US-IA;US-LA;US-ME;US-MI;US-MN;US-NC; |  |

## 06_compliance/fema_2026_import_payment_rules.csv

| Column | Type | Example | Meaning |
|---|---|---|---|
| regulation | text | 19(3) |  |
| plain_language_summary | text | Bank charges must be reasonable, and banks may not charge a  |  |
| how_the_app_can_use_it | text | Information only |  |
| source_url | text | https://m.rbi.org.in/scripts/BS_FemaNotifications.aspx?Id=13 |  |

## 06_compliance/gst_currency_conversion_slabs.csv

| Column | Type | Example | Meaning |
|---|---|---|---|
| amount_from_inr | integer | 1000000 |  |
| amount_to_inr | decimal | 1000000.0 |  |
| fixed_value_inr | integer | 5500 |  |
| rate_on_gross_amount | decimal | 0.001 |  |
| minimum_value_inr | decimal | 250.0 |  |
| maximum_value_inr | decimal | 60000.0 |  |
| rule | text | CGST Rule 32(2)(b)(iii) |  |
| source_url | text | https://cbic-gst.gov.in/pdf/CGST-Rules-2017-Part-A-Rules.pdf |  |

## 06_compliance/rbi_purpose_codes_business_payments.csv

| Column | Type | Example | Meaning |
|---|---|---|---|
| group | integer | 17 |  |
| group_name | text | Manufacturing services (goods for processing) |  |
| purpose_code | text | S1701 |  |
| description | text | Payments for processing of goods |  |
| source_url | text | https://rbidocs.rbi.org.in/rdocs/notification/PDFs/ASAP84021 |  |

## 07_synthetic_demo_data/bank_statement.csv

| Column | Type | Example | Meaning |
|---|---|---|---|
| line_id | text | BSL0102 |  |
| value_date | text | 2026-12-16 |  |
| description | text | SALARY BATCH NOV |  |
| reference | text | CBQ103500 |  |
| debit_inr | decimal | 418300.0 |  |

## 07_synthetic_demo_data/bank_statement_answer_key.csv

| Column | Type | Example | Meaning |
|---|---|---|---|
| line_id | text | BSL0102 |  |
| payment_id | text | PAY0500 |  |
| expected_result | text | unmatched |  |
| why | text | not a supplier payment |  |

## 07_synthetic_demo_data/invoices.csv

| Column | Type | Example | Meaning |
|---|---|---|---|
| invoice_id | text | INV0500 |  |
| invoice_number | text | KP-2026-1500 |  |
| supplier_id | text | SUP017 |  |
| issue_date | text | 2026-12-09 |  |
| due_date | text | 2027-01-23 |  |
| amount | decimal | 726800.0 | Invoice amount in its own currency |
| currency | text | JPY |  |
| purpose_code | text | S0102 |  |

## 07_synthetic_demo_data/payments.csv

| Column | Type | Example | Meaning |
|---|---|---|---|
| payment_id | text | PAY0500 |  |
| invoice_id | text | INV0500 |  |
| supplier_id | text | SUP017 |  |
| provider_id | text | PROV_B |  |
| reference | text | CBQ103500 |  |
| sent_at_ist | text | 2026-12-16 10:17 |  |
| processing_start_date | text | 2026-12-16 | Next business day if sent after cutoff |
| amount | decimal | 726800.0 | Invoice amount in its own currency |
| currency | text | JPY |  |
| mid_market_rate | decimal | 0.568483 | INR per unit of the invoice currency (ECB) |
| usd_inr_rate | decimal | 92.1 | INR per USD on the same day; used for USD fees |
| fx_markup_cost_inr | decimal | 5784.43 | A x r x m |
| fees_incl_gst_inr | decimal | 0.0 | Fixed, percentage and intermediary fees plus 18% GST |
| total_cost_inr | decimal | 5784.43 | Markup cost plus fees |
| true_cost_pct | decimal | 1.4 | Total cost / (A x r) x 100 |
| total_debit_inr | decimal | 418957.87 | Rupees leaving the payer account |
| beneficiary_account | text | DEMO-JP-55487493 | Account actually paid; compare with suppliers.bank_account |
| status | text | credited |  |
| credited_date | text | 2026-12-21 |  |
| business_days_to_arrive | integer | 3 | Counted from processing_start_date |

## 07_synthetic_demo_data/planted_problems.csv

| Column | Type | Example | Meaning |
|---|---|---|---|
| payment_id | text | PAY0499 |  |
| invoice_id | text | INV0499 |  |
| supplier_id | text | SUP004 |  |
| problem_type | text | changed_account |  |
| explanation | text | Beneficiary account DEMO-US-34719853 differs from supplier m |  |

## 07_synthetic_demo_data/suppliers.csv

| Column | Type | Example | Meaning |
|---|---|---|---|
| supplier_id | text | SUP022 |  |
| name | text | Anatolia Yarn AS |  |
| country | text | TR |  |
| currency | text | USD |  |
| bank_account | text | DEMO-TR-10804661 |  |

## 08_similar_github_projects/projects.csv

| Column | Type | Example | Meaning |
|---|---|---|---|
| repository | text | AllRates-Today/central-bank-exchange-rates |  |
| url | text | https://github.com/AllRates-Today/central-bank-exchange-rate |  |
| topic | text | Exchange rates |  |
| licence | text | Not recognised by GitHub |  |
| commit | text | 0ce259652296049e974ba4d893632b5c3b786c5e |  |
| data_files_copied | integer | 0 |  |
| what_it_offers | text | Not opened; description says daily rates from 141 central ba |  |
| status | text | link only |  |
