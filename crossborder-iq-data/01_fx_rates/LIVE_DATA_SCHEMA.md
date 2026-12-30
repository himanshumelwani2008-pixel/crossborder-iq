# Live FX data schema (version 1)

`latest_rates_live.json`, `latest_rates_cache.json`, and `latest_rates_fallback.json` share the same top-level shape. The only difference is `status`: `live`, `cached`, or `fallback`.

Each `rates` entry is keyed by a pair such as `USD_INR` and contains `name`, numeric `value`, `as_of` (source observation date), `fetched_at` (retrieval timestamp), `source`, and `status`. Values mean INR per one unit of the foreign currency.

The refresh script pins the ECB provider and derives all requested rates from the same EUR-base observation set. This avoids mixing blended-provider current rates with ECB-only history. Rates are reference rates, not bank/provider executable quotes.
