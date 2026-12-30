# GST foreign-currency valuation notes for CrossBorder IQ

## Rule 34 — valuation of taxable supplies in a currency other than INR
- Taxable goods: use the exchange rate notified by the Board under section 14 of the Customs Act, 1962 for the date of time of supply under CGST Act section 12.
- Taxable services: use the exchange rate determined under generally accepted accounting principles (GAAP) for the date of time of supply under CGST Act section 13.
- This is a GST valuation rule. It is not a rule for choosing the commercial FX quote used by a bank to execute an international payment.

Official current CBIC Tax Information Portal:
https://taxinformation.cbic.gov.in/content-page/explore-rules/1000120/1000001

## Rule 32(2) — money-changing service valuation is a different topic
Rule 32(2) concerns valuation of the supplier's service when buying/selling foreign currency, including money changing. Do not label the amount bands in the previous `gst_currency_conversion_slabs.csv` as GST rates or as the general FX conversion rule for invoices.

CBIC valuation rules:
https://cbic-gst.gov.in/valuation-rules.html

## Data-model guidance
Keep separate fields:
- `commercial_execution_rate`: provider's executable quote (provider + quote timestamp)
- `reference_rate`: market/reference rate for analytics
- `gst_valuation_rate`: rate selected under Rule 34 for GST valuation, with supply type and time-of-supply evidence
- `gst_service_valuation_method`: only when modelling a money-changing service under Rule 32(2), with method and basis recorded

Do not calculate GST liability from an FX conversion rate alone. The applicable tax treatment depends on the nature of supply, place/time of supply, supplier status and other facts. Route legal/tax determinations to a qualified professional.
