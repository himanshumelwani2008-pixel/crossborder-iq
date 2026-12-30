# Live data bundle — CrossBorder IQ

## Data included now

`ecb_official_snapshot_2026-12-24.json` and `.csv` contain the latest official ECB reference fixing verified while this package was assembled (24 December 2026). The snapshot was retrieved/verified on 28 December 2026. It is labelled **CACHED**, not LIVE, because a packaged file cannot keep updating after download. The ECB says reference rates are normally updated on working days and are informational, not transaction quotes.

## Make the package refresh itself when run online

From the project root:

```bash
python -m pip install -r requirements.txt
# Optional: set FRED_API_KEY in your environment for FRED observations
python scripts/refresh_all_live_data.py
```

The script independently refreshes:

- ECB FX reference rates via the ECB-specific Frankfurter provider endpoint;
- FRED Brent, broad USD index, VIX and US 10-year series (requires a registered FRED API key);
- official RBI press-release and notification RSS feeds.

Results are written under `12_live_data/`. A failed source is recorded as ERROR/BLOCKED; it is never replaced with fabricated values. The script does not erase prior successful files on failure.

## Status meanings

- `LIVE`: retrieved successfully during the current script run.
- `CACHED`: last successfully retrieved or independently verified observation, not fetched during the current run.
- `FALLBACK`: packaged recovery snapshot.
- `BLOCKED`: a required credential or external dependency is missing.
- `ERROR` / `unavailable`: refresh failed.

## Important limitations

1. This archive contains a verified ECB snapshot dated 24 December 2026, not a streaming market feed.
2. FRED cannot be refreshed until the project owner supplies `FRED_API_KEY`; never put the key in source control or frontend code.
3. RBI RSS endpoints are included from the official RBI RSS directory. Actual feed retrieval occurs when the refresh script runs on a machine with internet access.
4. FX reference rates are not the rate a bank or payment provider guarantees. Provider spreads, fees and settlement estimates must remain separate.
5. Do not use this demo as a live payment execution, compliance decision or regulated financial service.

## Official sources

- ECB rates: https://www.ecb.europa.eu/stats/policy_and_exchange_rates/euro_reference_exchange_rates/html/index.en.html
- Frankfurter: https://frankfurter.dev/
- FRED API key: https://fred.stlouisfed.org/docs/api/api_key.html
- FRED observations: https://fred.stlouisfed.org/docs/api/fred/series_observations.html
- RBI RSS directory: https://www.rbi.org.in/Scripts/rss.aspx
- RBI press releases RSS: https://rbi.org.in/pressreleases_rss.xml
- RBI notifications RSS: https://rbi.org.in/notifications_rss.xml
