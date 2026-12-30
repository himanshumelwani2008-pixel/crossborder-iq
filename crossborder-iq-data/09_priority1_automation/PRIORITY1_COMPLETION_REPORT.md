# Priority 1 completion report — real financial data

Prepared from the uploaded archive on 2026-12-26 17:22 UTC.

## What is completed in this update
- Added an automated Frankfurter v2 FX refresh script with timestamped provenance and last-known-good fallback. It requests each foreign currency as base and INR as quote, preserving the dataset's INR-per-unit convention.
- Added a daily comparison file and summary comparing the archive's Frankfurter/ECB USD-INR series with Federal Reserve H.10.
- Added rolling 20/60-trading-day annualised volatility, return z-scores and statistical unusual-move labels.
- Added daily-return correlation outputs for USD/INR versus Brent, broad USD index, VIX and US Treasury yields.
- Audited existing event rows and added a verification status rather than silently treating secondary/unverified claims as facts.
- Added event-window observations around events with sufficiently credible source status.

## FX comparison results
- Shared observations: 2,952 (2014-12-31 to 2026-12-18).
- Mean absolute percentage difference: 0.0789%.
- Median absolute percentage difference: 0.0512%.
- Maximum absolute percentage difference: 1.2017%.
- Different fixings and publication calendars can explain some differences. The validator flags discrepancies; it does not declare one source wrong.

## Descriptive daily-return correlations
See `02_market_drivers/market_driver_correlation_summary.csv`. Correlation is not causation; the series have missing values and non-identical market calendars.
- usd_broad_index_return_pct: 0.3468 (n=3,068).
- vix_change_pct: 0.1469 (n=3,068).
- us_10y_change_pp: -0.0438 (n=2,861).
- us_2y_change_pp: -0.0289 (n=2,861).
- brent_return_pct: -0.0270 (n=3,068).

## Economic driver interpretation
- RBI research identifies crude oil, gold, stock prices, VIX and portfolio flows as relevant variables in INR exchange-rate dynamics.
- RBI analysis also discusses DXY, oil, portfolio flows, US financial conditions and volatility as drivers during stress episodes.
- This pack currently has oil, broad USD index, VIX and US Treasury yields. It does not yet have reliable daily India net FPI flow data in this folder; do not imply it does.

## Event audit caveats
- The official RBI MPC schedule lists meeting windows in 2026 and 3–5 February 2027. A meeting-window end date is not automatically proof of the exact policy decision release time.
- Existing event rows supported only by secondary news or generic RBI URLs are labelled unverified. Do not use their details as confirmed event labels until a primary source is attached.
- FOMC dates link to the official Federal Reserve calendar; validate each row against the specific calendar year and distinguish statement release date from meeting end.

## Run the refresh
```bash
pip install requests pandas numpy
python scripts/refresh_fx_rates.py --currencies USD,EUR,GBP,SGD,JPY,CNY,AUD,CAD,CHF,HKD,THB,MYR,KRW
python 09_priority1_automation/validate_fx_sources.py
```

## Important operational rules
- Show `rate_date` and `fetched_at_utc` separately in the UI.
- Show a stale-cache warning whenever fallback data is used.
- If there is no valid cache, show 'rate unavailable'; never fabricate a rate.
- These are reference rates, not executable bank quotes.
- Statistical unusual-move labels are monitoring signals, not trading advice or payment recommendations.
- Keep synthetic provider fees separate from real data.

## Sources
- Frankfurter API and methodology: https://frankfurter.dev/ and https://frankfurter.dev/methodology/
- Federal Reserve H.10 data: https://fred.stlouisfed.org/series/DEXINUS
- RBI research on INR exchange-rate drivers: https://www.rbi.org.in/Scripts/PublicationsView.aspx?id=21336
- RBI research on FX intervention and volatility: https://www.rbi.org.in/Scripts/BS_ViewBulletin.aspx?Id=23129
- RBI research on US monetary-policy spillovers: https://www.rbi.org.in/Scripts/BS_ViewBulletin.aspx?Id=24590
- RBI MPC 2026–27 schedule: https://www.rbi.org.in/Scripts/BS_PressReleaseDisplay.aspx?prid=62422
- Federal Reserve FOMC calendars: https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm

## Latest supplied offline snapshot
The original archive already contains a dated 24 December 2026 ECB/Frankfurter reference snapshot in `01_fx_rates/latest_rates_fallback.json`; this update preserves it as `reference_snapshot_2026-12-24.json`. It is explicitly labelled as dated/offline, not a live quote. The refresh script has been added but not executed here because the file-building environment has no direct internet access.
