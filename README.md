# CrossBorder IQ – Intelligent International Payment Platform

A prototype of an intelligent international payment platform, built for a hackathon.

Two Backend A modules are implemented:

* the **Cost Engine**, which calculates the true cost of paying a
  foreign-currency invoice from INR through each payment route and ranks the
  routes from cheapest to most expensive; see
  [Backend A – Cost Engine](#backend-a--cost-engine-module-1) and
  [docs/cost_engine.md](docs/cost_engine.md);
* the **Arrival Estimator**, which estimates when a payment is likely to
  arrive through each route; see
  [Backend A – Arrival Estimator](#backend-a--arrival-estimator-module-2) and
  [docs/arrival_estimator.md](docs/arrival_estimator.md).

> All payment providers, fees and payment histories in this project are synthetic.
> The platform does not transfer real money.

**Run the local full-stack demo** (backend + React frontend): see
[docs/local_demo.md](docs/local_demo.md). Local use only; there is no user login.

## Folder structure

| Folder | Purpose |
|---|---|
| `backend/` | Server-side code |
| `frontend/` | User interface |
| `data/` | Data collection and preparation |
| `docs/` | Project documentation |
| `tests/` | Tests |

## Team responsibilities

| Role | Responsibility |
|---|---|
| Backend A | Payment cost calculation |
| Backend B | Transaction risk assessment |
| Backend C | Payment tracking, reconciliation and backend integration |
| Data | Data collection and preparation |
| Frontend | User interface |

## Modules

| Module | Owner | Status | Docs |
|---|---|---|---|
| Cost Engine (`backend/cost_engine.py`) | Backend A | Module 1 ready for integration | [docs/cost_engine.md](docs/cost_engine.md) |
| Arrival Estimator (`backend/arrival_estimator.py`) | Backend A | Module 2 implemented; served by `GET /arrival-estimates` (synthetic settlement history) | [docs/arrival_estimator.md](docs/arrival_estimator.md) |
| Provider configuration and quotes (`backend/provider_configs.py`, `backend/route_quotes.py`) | Backend A | Module 3 ready for Backend C integration (PR #3); AED/AUD/CAD pricing and the official Data package pending | [docs/backend_c_integration.md](docs/backend_c_integration.md); [docs/cost_engine.md](docs/cost_engine.md), section 18 |
| Main application integration (`app/main.py`, `app/integration/`) | Backend A | Optional mounting of Backend B's risk routes (`CBIQ_RISK_ROUTES=mounted`) behind the prototype internal key; in-process Backend C adapters. D7 resolutions endpoint and upload access control await Backend C | [docs/backend_a_integration.md](docs/backend_a_integration.md#main-application-integration-backend-a) |
| Frontend contract (`docs/openapi/`, `docs/frontend_backend_integration.md`) | Backend A | OpenAPI 3.1 documents checked against the code; optional CORS (`CBIQ_CORS_ORIGINS`); no user authentication exists yet | [docs/frontend_backend_integration.md](docs/frontend_backend_integration.md) |

### Backend A – Cost Engine (Module 1)

Calculates the true cost of paying a foreign-currency invoice from INR through
each payment route (Bank wire, Provider A, Provider B, Provider C, all
fictional), and ranks the routes from cheapest to most expensive.

Main features:

- **Full cost breakdown per provider**: FX markup, fixed fee, percentage fee,
  intermediary bank charge, tax on fees, total additional cost, total rupee
  outlay and true cost percentage.
- **Ranking from calculated costs**: nothing is hardcoded, and the cheapest
  route changes with invoice size. Ranking uses unrounded costs, so a
  provider that is cheaper by less than a paisa still ranks first.
  Providers with genuinely equal costs are sorted by name.
- **Decimal arithmetic only**: floats are rejected. Each output is rounded
  once, with `ROUND_HALF_UP`, to 2 places for INR and 4 for the true cost %.
  The engine uses a local working precision of 50 significant digits.
- **Clear validation**: invalid invoices, rates, tax rates or provider
  configurations raise `ValueError` with a plain message.
- **Ready for integration**: plain Python with no web framework, database or
  network calls. Provider configurations and the mid-market rate are inputs.
- **One pricing source**: provider prices live only in
  `crossborder-iq-data/07_synthetic_demo_data/providers.json` (synthetic
  demonstration values, fixed and intermediary fees in USD).
  `get_provider_configs` loads it and converts those fees into the invoice
  currency. Exchange rates are inputs (INR per 1 unit, so per 1 yen for
  JPY); nothing is fetched or filled in.
- **Currencies**: eight are supported by the conversion (USD, EUR, GBP,
  SGD, JPY, AED, AUD, CAD). **No currency has explicit written Data-team
  pricing approval.** Pricing is enabled for USD, EUR and JPY by project
  decision (USD and JPY preserve existing behaviour; EUR also needs an
  approved, matching EUR rate). **GBP, SGD, AED, AUD and CAD always come
  back `unavailable` / `pricing_not_approved`** until the Data team
  confirms in writing. With the shared snapshot
  `12_live_data/fx_latest.json`, USD and JPY can be quoted; EUR comes back
  `missing_rate`.
- **Quotes for Backend C**: `quote_invoice_routes(invoice, inr_rates)`
  returns every provider's quote, ranked, or an explicit `unavailable`
  result. Every `CostQuote` carries `provider_id` and `provider_name`
  (`BANK` / `Bank wire`, `PROV_A` / `Provider A`, `PROV_B` / `Provider B`,
  `PROV_C` / `Provider C`). The full contract, including signatures,
  schema, errors, the Data package pin and the handoff rules, is in
  [docs/backend_c_integration.md](docs/backend_c_integration.md).
- **Ownership**: the Data team owns provider ids, names and seed records;
  Backend A owns pricing logic and values; Backend C exposes the API.
- **Official Data package**: Backend A and Backend C must both use
  `CrossBorderIQ_Updated_2026-12-29_Updated.zip`, with SHA-256
  `ea3452d573e826e4c0fc4fb4793627ddf0de3355b6a6e7e0d90482067cb98922`
  (revision 2026-12-29). **Backend A has not verified it**: the archive has
  not been available to Backend A. An unverified reference archive built
  from the upload branch is used only for exploratory tests (see the
  contract, section 2).

```python
from backend.cost_engine import compare_routes
from backend.cost_models import Invoice, ProviderConfig
from backend.provider_configs import get_provider_configs
from backend.route_quotes import quote_invoice_routes
```

Run its tests from the repository root:

```bash
python -m pytest tests/test_cost_engine.py tests/test_provider_configs.py tests/test_route_quotes.py -v
```

See [docs/cost_engine.md](docs/cost_engine.md) for formulas, worked examples,
the canonical pricing and currency conversion, and
[docs/backend_c_integration.md](docs/backend_c_integration.md) for the
Backend C integration contract.

### Backend A – Arrival Estimator (Module 2)

Estimates when a payment is likely to reach the beneficiary through each
route, as an earliest / expected / latest arrival window. It uses the
provider's cutoff time, timezone, business days and configured holidays,
plus historical settlement times.

Main features:

- **Cutoff and timezone rules**: each provider's cutoff is applied in its own
  IANA timezone (standard-library `zoneinfo`), including daylight-saving
  changes. A payment at or after the cutoff moves to the next business day.
- **Business-day calendar**: weekends and configured holidays are skipped.
  Weekdays and holidays are set per provider; no holidays are built in.
- **Historical analysis**: 10th / 50th / 90th nearest-rank percentiles of
  past settlement times, for the same provider and corridor only. Invalid
  records are excluded with a reason.
- **Honest output**: a data-quality rating (high / medium / low / none),
  warnings for small samples, a plain-language explanation, and an
  `insufficient_data` result instead of a guess when there is no history.
  Estimates are never guarantees.
- **Provider comparison**: providers are ranked by expected arrival. One
  provider's missing data or bad configuration does not stop the others.

```python
from backend.arrival_estimator import compare_arrivals, estimate_arrival
from backend.arrival_models import ProviderArrivalConfig, SettlementObservation
```

Run its tests from the repository root:

```bash
python -m pytest tests/test_arrival_estimator.py -v
```

On Windows, also run `pip install tzdata` (Windows has no built-in timezone
database). One test also runs `mypy --strict` on the documented usage
example; it is reported as **skipped** if mypy is not installed
(`pip install mypy` to run it).

No settlement dataset exists in `data/` yet; see
[docs/arrival_estimator.md](docs/arrival_estimator.md) for the record format
the Data team should supply.

> **Integration note (Backend C):** `parse_settlement_records` needs valid
> provider calendars. If any calendar passed to it is invalid (for example an
> unknown timezone) or two share a name, the **whole call** raises
> `ValueError`. Pass it only calendars that pass
> `validate_provider_arrival_config`; `compare_arrivals` can still receive
> every provider and reports invalid ones as `error` entries. See
> [Integration](docs/arrival_estimator.md#15-integration) for example code.

## Getting started

```bash
git clone https://github.com/himanshumelwani2008-pixel/crossborder-iq.git
cd crossborder-iq
```

## Running the backend

See [docs/backend_architecture.md](docs/backend_architecture.md) for start commands,
environment variables and data files.

```bash
pip install -r requirements-dev.txt
uvicorn app.main:app
```

## Running the tests

Requires Python 3.11+. Run from the repository root:

```bash
pip install -r requirements-dev.txt
```

```bash
python -m pytest tests/ -v
```

Whole-backend checks added for frontend integration:

```bash
python -m pytest tests/test_frontend_contract.py tests/test_backend_real_http.py tests/test_backend_a_*.py -v
```

After changing a route or schema, regenerate the published OpenAPI documents:

```bash
python scripts/export_openapi.py
```

Response-time measurement (synthetic data, no target defined):

```bash
python scripts/measure_performance.py
```

Frontend developers: start with [docs/frontend_backend_integration.md](docs/frontend_backend_integration.md)
and [docs/openapi/](docs/openapi/).
