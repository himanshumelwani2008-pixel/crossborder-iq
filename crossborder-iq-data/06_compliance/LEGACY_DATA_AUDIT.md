# Legacy compliance files — migration notes

The following files are retained unchanged for traceability, but should not be treated as the current canonical compliance dataset:

- `fema_2026_import_payment_rules.csv`: partial earlier summary; use `fema_trade_rules_2026_v2.csv` and the RBI consolidated regulation/FAQ.
- `rbi_purpose_codes_business_payments.csv`: earlier subset points to a legacy source. Use `rbi_business_payment_purpose_codes_2026.csv` for the included business-relevant codes from the newer RBI purpose-code annexure. The included list is a scoped subset, not the entire purpose-code catalogue.
- `gst_currency_conversion_slabs.csv`: the name is misleading. It describes a money-changer service valuation method (Rule 32(2)(b)), not general foreign-currency invoice conversion and not GST tax rates. Use `gst_rule34_fx_valuation.csv` for Rule 34 treatment and `GST_FX_VALUATION_NOTES.md` for separation of concepts.
- `compliance_checklist.yaml`: prior checklist contains bank-practice document examples marked unverified. Use `compliance_checklist_v2.yaml` and keep bank-specific requirements configurable.

No file in this package determines whether a particular remittance is legally permitted or what tax is due. The AD bank and qualified legal/tax professionals determine transaction-specific treatment.
