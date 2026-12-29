# CrossBorder IQ – Intelligent International Payment Platform

A prototype of an intelligent international payment platform, built for a hackathon.

This repository currently holds only the folder structure. No code has been added yet.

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

## Getting started

```bash
git clone https://github.com/himanshumelwani2008-pixel/crossborder-iq.git
cd crossborder-iq
```

## Backend A – Cost Engine

Estimates the INR cost of paying a foreign-currency invoice through each payment provider and picks the cheapest. It is a plain Python module with no API endpoint of its own. Backend C imports it from the main FastAPI app.

| File | Purpose |
|---|---|
| `backend/services/cost_engine.py` | Calculation functions |
| `backend/schemas/cost.py` | Pydantic input/output models |
| `backend/data/providers.json` | **Fictional** sample providers (not real quotes; replace before real use) |
| `backend/tests/test_cost_engine.py` | Tests |

**Formula:** `Cost = A*r*m + (1+t)*r*(F+I+p*A)`, `Total INR Outlay = A*r + Cost`, `True Cost % = Cost / (A*r) * 100`.
`F` and `I` are in the invoice currency; rates are decimals (`0.015` = 1.5 %); tax applies to `F`, `I` and the percentage fee but not the FX markup.

**Money handling:** all maths uses `Decimal`, unrounded until the end. INR outputs are rounded to 2 decimal places and `true_cost_percentage` to 4, both with `ROUND_HALF_UP`. In JSON, Decimal fields are serialised as **strings** (e.g. `"841232.93"`) so no precision is lost.

The result is an **estimate**, not the final amount a bank will debit. Actual debits, variance and reconciliation are Backend C's.

### Using it from Backend C

```python
from backend.schemas.cost import CostCalculationInput, ProviderComparison
from backend.services.cost_engine import (
    CostEngineError, compare_providers, find_cheapest_provider, load_providers,
)

providers = load_providers()  # or load_providers("path/to/other.json")
invoice = CostCalculationInput(invoice_amount="10000", currency="USD", exchange_rate="83.25")

comparison = compare_providers(invoice, providers)   # all providers, cheapest first
cheapest = find_cheapest_provider(invoice, providers)

# In a FastAPI route, CostCalculationInput can be the request body and
# ProviderComparison the response_model. Invalid input raises
# pydantic.ValidationError (FastAPI returns 422 automatically); provider
# problems raise CostEngineError, a ValueError subclass, which should map to a 500 (bad server config).
```

### Running the tests

```bash
pip install -r backend/requirements.txt
```

```bash
python -m pytest backend/tests
```
