# CrossBorder IQ — Priority 2 compliance completion

Prepared: 2026-12-26

## What was updated
1. Added a regulatory change log for FEMA 2026 trade regulations and amendments.
2. Added `fema_trade_rules_2026_v2.csv`, using the RBI consolidated text and November 2026 FAQ.
3. Added scoped business-relevant 2026 RBI payment and receipt purpose-code datasets.
4. Added GST Rule 34 currency valuation guidance for goods and services.
5. Corrected the conceptual labelling around the old GST currency-conversion file: Rule 32 money-changer valuation is not a general invoice FX conversion rule or GST tax slab.
6. Added a versioned compliance checklist and legacy-file migration notes.
7. Added an official source register.

## High-impact regulatory corrections
- FEMA 23(R)/2026-RB took effect 2026-10-01 for transactions undertaken on/after that date. Earlier-started transactions remain under the framework in force when they commenced.
- Second amendment, FEMA 23(R)/(2)/2026-RB, published 2026-11-02, effective 2026-10-01.
- For service exports, RBI FAQ explains the EDF threshold: resident individuals are treated as having submitted EDF when they provide the necessary details to their AD; non-individuals file EDF when each inward service remittance exceeds INR 10 lakh.
- RBI FAQ says SOFTEX was discontinued from 2026-10-01; route relevant non-individual software exporters to EDF process.
- For service imports, the FAQ distinguishes resident individuals and non-individuals up to INR 10 lakh from non-individual importers with invoice/contract value above INR 10 lakh.
- RBI FAQ states AD banks continue E/IDPMS reporting of remittance messages even for service transactions up to the threshold.
- GST Rule 34: goods use CBIC-notified Customs Act section 14 exchange rate; services use GAAP-determined exchange rate, each at the relevant time-of-supply date.

## Data implementation notes
- The purpose-code files are intentionally scoped subsets for common B2B CrossBorder IQ use cases, not a complete list of all RBI purpose codes.
- Always preserve code, official description, direction (payment/receipt), source URL, effective version, and AD confirmation status.
- Do not infer purpose code from a supplier country or currency alone.
- Make document requirements and advance-remittance thresholds configurable per AD bank's published trade policy/SOP.
- The app should present regulatory information as an informational checklist and route uncertain cases to the AD bank.

## Validation status
- Source links are official RBI / CBIC pages or official RBI annexure PDFs.
- No legal opinion has been provided.
- RBI FAQ is explanatory guidance; the regulation and applicable FEMA law prevail.
- Tax treatment depends on transaction facts; the app must not calculate GST payable from FX rate alone.
- The legacy files remain for traceability and are explicitly marked as non-canonical in `LEGACY_DATA_AUDIT.md`.

## Files to use as canonical in integration
- `06_compliance/fema_trade_rules_2026_v2.csv`
- `06_compliance/compliance_checklist_v2.yaml`
- `06_compliance/rbi_business_payment_purpose_codes_2026.csv`
- `06_compliance/rbi_business_receipt_purpose_codes_2026.csv`
- `06_compliance/gst_rule34_fx_valuation.csv`
- `06_compliance/GST_FX_VALUATION_NOTES.md`
- `06_compliance/priority2_regulatory_change_log.csv`
- `06_compliance/priority2_official_source_register.csv`
