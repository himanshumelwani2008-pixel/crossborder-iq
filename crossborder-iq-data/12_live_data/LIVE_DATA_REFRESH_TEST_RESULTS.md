# Live data refresh package — verification report

Package date: 28 December 2026

## Included
- Official ECB reference-rate snapshot dated 24 December 2026, marked CACHED.
- Correctly separated last-known-good cache and fallback states.
- Runtime refresh utility for ECB/Frankfurter, FRED, and official RBI RSS.
- Source URLs, observation dates, retrieval metadata, and operating instructions.

## Automated verification
- Python compilation: passed for both FX refresh scripts.
- Existing automated suite: 28/28 tests passed.
- ZIP integrity: verified after packaging.
- Existing tests include mocked live FX/FRED/RBI paths; these validate parsing and application behaviour, not live external connectivity.

## Not performed in this build environment
- Direct live API request: unavailable because the archive-building runtime had no outbound DNS/network access.
- FRED live retrieval: requires the owner's registered FRED_API_KEY.
- RBI RSS live retrieval: must be executed from an internet-connected machine.

## Accurate status
The package contains the latest official ECB fixing visible at build time (24 Dec 2026), not a real-time quote. The live connectors are included and ready to run. Do not mark FRED/RBI as live until the refresh script reports LIVE on the user's machine.
