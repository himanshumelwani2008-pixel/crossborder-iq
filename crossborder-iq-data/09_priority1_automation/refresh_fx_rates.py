#!/usr/bin/env python3
"""Fetch consistent ECB reference rates and emit the CrossBorder IQ live-data schema.

All currencies are derived from one ECB EUR-base observation set so the values
are internally consistent. Rates are reference rates, not executable quotes.
"""
import argparse, json, sys
from datetime import datetime, timezone
from pathlib import Path
import requests

ROOT = Path(__file__).resolve().parents[1]
FX_DIR = ROOT / "01_fx_rates"
OUT = FX_DIR / "latest_rates_live.json"
CACHE = FX_DIR / "latest_rates_cache.json"
FALLBACK = FX_DIR / "latest_rates_fallback.json"
API = "https://api.frankfurter.dev/v2/providers/ecb/rates"
DEFAULT_CURRENCIES = "USD,EUR,GBP,SGD,JPY,CNY,AUD,CAD,CHF,HKD,THB,MYR,KRW"

def load_schema(path, status):
    payload = json.loads(path.read_text(encoding="utf-8"))
    rates = payload.get("rates")
    if not isinstance(rates, dict):
        raise ValueError(f"{path.name} must contain an object named 'rates'")
    for key, item in rates.items():
        if not isinstance(item, dict) or not isinstance(item.get("value"), (int, float)):
            raise ValueError(f"Invalid rate record: {key}")
        if item["value"] <= 0:
            raise ValueError(f"Non-positive rate: {key}")
        item["status"] = status
    payload["status"] = status
    return payload

def fetch(currencies, timeout=10):
    # ECB publishes EUR as its pivot. Fetch EUR/INR and all requested EUR/FX
    # rows together, then derive INR per one unit of each foreign currency.
    quotes = sorted(set(currencies) | {"INR"})
    response = requests.get(API, params={"base": "EUR", "quotes": ",".join(quotes)}, timeout=timeout)
    response.raise_for_status()
    rows = response.json()
    if not isinstance(rows, list):
        raise ValueError("ECB endpoint did not return a list")
    by_quote = {}
    for row in rows:
        if row.get("base") != "EUR":
            continue
        value = row.get("rate")
        quote = row.get("quote")
        if quote and isinstance(value, (int, float)) and value > 0:
            by_quote[quote] = {"value": float(value), "date": row.get("date")}
    if "INR" not in by_quote:
        raise ValueError("ECB response did not contain a valid EUR/INR rate")
    eur_inr = by_quote["INR"]["value"]
    fetched_at = datetime.now(timezone.utc).isoformat()
    source = "European Central Bank via Frankfurter provider endpoint"
    result = {}
    for currency in currencies:
        if currency == "EUR":
            value = eur_inr
            dates = [by_quote["INR"]["date"]]
        else:
            if currency not in by_quote:
                raise ValueError(f"ECB response did not contain {currency}")
            value = eur_inr / by_quote[currency]["value"]
            dates = [by_quote["INR"]["date"], by_quote[currency]["date"]]
        if value <= 0:
            raise ValueError(f"Invalid derived rate for {currency}")
        as_of = min(d for d in dates if d)
        pair = f"{currency}_INR"
        result[pair] = {"name": pair, "value": round(value, 10), "as_of": as_of,
                        "fetched_at": fetched_at, "source": source, "status": "live"}
    return {"schema_version": 1, "base": "INR",
            "quote_convention": "INR per 1 unit of foreign currency",
            "rates": result, "source": source, "status": "live",
            "fetched_at": fetched_at,
            "rate_type": "ECB reference rate; not an executable provider quote"}

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--currencies", default=DEFAULT_CURRENCIES)
    parser.add_argument("--timeout", type=int, default=10)
    args = parser.parse_args()
    currencies = [x.strip().upper() for x in args.currencies.split(",") if x.strip() and x.strip().upper() != "INR"]
    if not currencies:
        raise SystemExit("Provide at least one foreign currency")
    try:
        payload = fetch(currencies, args.timeout)
        OUT.write_text(json.dumps(payload, indent=2) + "\\n", encoding="utf-8")
        CACHE.write_text(json.dumps(payload, indent=2) + "\\n", encoding="utf-8")
        print(json.dumps(payload, indent=2))
        print(f"Saved live snapshot and last-known-good cache: {OUT}")
    except Exception as exc:
        print(f"FX refresh failed: {exc}", file=sys.stderr)
        # Keep the last-good cache separate from the packaged fallback.
        for path, status in ((CACHE, "cached"), (FALLBACK, "fallback")):
            if path.exists():
                try:
                    payload = load_schema(path, status)
                    payload["fallback_reason"] = str(exc)
                    print(json.dumps(payload, indent=2))
                    print(f"Using {status} data from {path}; preserve each record's as_of date.", file=sys.stderr)
                    return
                except Exception as cache_error:
                    print(f"Ignoring invalid {path.name}: {cache_error}", file=sys.stderr)
        raise SystemExit("No valid cached or fallback rates; report rates unavailable. Never invent a rate.")

if __name__ == "__main__":
    main()
