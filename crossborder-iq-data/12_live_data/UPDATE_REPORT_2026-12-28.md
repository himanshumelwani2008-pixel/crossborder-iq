# Live data package update — 28 December 2026

## Added
- Official ECB reference-rate snapshot dated 24 December 2026 (latest fixing visible in ECB table at package assembly).
- Derived INR-per-unit cross rates using one EUR pivot.
- Cached snapshot in the existing fallback schema.
- Refresh utility for ECB/Frankfurter, FRED, and RBI RSS.
- Source provenance, status semantics, and operating instructions.

## Verified values
EUR/INR = 99.3505; EUR/USD = 1.0695; EUR/GBP = 0.83718; EUR/SGD = 1.3894; EUR/JPY = 173.21 (all ECB fixing dated 2026-12-24). Other INR cross-rates are derived as EUR/INR divided by EUR/foreign-currency fixing.

## Not claimed as live
The archive-builder had no direct outbound network access, so no API request was executed from this environment. The included ECB data is marked CACHED with its actual observation date. FRED needs the owner's API key. RBI RSS is configured for refresh but was not downloaded into this archive.

## Verification source
ECB official exchange-rate table and PDF, dated 24 December 2026: https://www.ecb.europa.eu/stats/policy_and_exchange_rates/euro_reference_exchange_rates/html/index.en.html
Frankfurter API documentation: https://frankfurter.dev/
FRED API key documentation: https://fred.stlouisfed.org/docs/api/api_key.html
RBI RSS directory: https://www.rbi.org.in/Scripts/rss.aspx
