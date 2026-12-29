# CrossBorder IQ – Intelligent International Payment Platform

A prototype of an intelligent international payment platform, built for a hackathon.

The first backend module is implemented: the **Backend A Cost Engine**. It
calculates the true cost of paying a foreign-currency invoice from INR
through each payment route and ranks the routes from cheapest to most
expensive. See [Backend A – Cost Engine](#backend-a--cost-engine-module-1)
below and [docs/cost_engine.md](docs/cost_engine.md).

> All payment providers, fees and payment histories in this project are synthetic.
> The platform does not transfer real money.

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

### Backend A – Cost Engine (Module 1)

Calculates the true cost of paying a foreign-currency invoice from INR through
each payment route (Bank Wire, Provider A, Provider B, Provider C, all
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

```python
from backend.cost_engine import compare_routes
from backend.cost_models import Invoice, ProviderConfig
```

Run its tests from the repository root:

```bash
python -m pytest tests/test_cost_engine.py -v
```

See [docs/cost_engine.md](docs/cost_engine.md) for formulas, worked examples
and the Backend C integration guide.

## Getting started

```bash
git clone https://github.com/himanshumelwani2008-pixel/crossborder-iq.git
cd crossborder-iq
```

## Running the tests

Requires Python 3.11+ and pytest. Run from the repository root:

```bash
pip install pytest
```

```bash
python -m pytest tests/ -v
```
