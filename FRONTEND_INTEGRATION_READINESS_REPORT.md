# Frontend integration readiness report

Date: 2027-01-02, branch `backend/completion` (local, not pushed). Synthetic data only.

## Classification

| Use | Status |
|---|---|
| A frontend developed against a **local or private** backend | COMPLETE WITH DOCUMENTED LIMITATION |
| A frontend exposed to real users | BLOCKED BY EXTERNAL OWNER: no user authentication or authorisation (register P1, P2) |

## Files for frontend developers

| File | Purpose |
|---|---|
| `docs/frontend_backend_integration.md` | the guide: start-up, base URL, authentication limits, CORS, endpoints, examples, errors, statuses, money and date rules, flows, retries, limits |
| `docs/openapi/crossborder-iq.json` | OpenAPI 3.1, default server (11 operations) |
| `docs/openapi/crossborder-iq-with-risk.json` | OpenAPI 3.1 with the six risk routes (17 operations) |
| `.env.example` | server settings (no secrets) and the single frontend setting (base URL) |
| `BACKEND_DEPENDENCY_REGISTER.md` | what is not decided yet |

## Checklist

| Item | Status | Evidence |
|---|---|---|
| 9.1 API inventory | COMPLETE | guide §5; pinned by `test_operations_are_exactly_the_published_ones`. No invented routes; missing features are listed as unavailable. |
| 9.2 OpenAPI | COMPLETE | Both documents pass openapi-spec-validator on 3.11 and 3.13 and equal the generated output (drift test). Fixed in this work: main-application 422 bodies were wrongly documented; the risk security scheme, 401 and 404/502/503 were missing; B's 422 text body was missing; the 422 wording differed between Python versions. |
| 9.3 Data contracts | COMPLETE WITH DOCUMENTED LIMITATION | OpenAPI schemas, plus guide §9–11 for money, dates, identifiers and statuses. Backend B's enum-like fields are plain strings in the schema; their values are documented and contract-tested (register B4). |
| 9.4 Statuses and errors | COMPLETE WITH DOCUMENTED LIMITATION | Statuses kept apart (guide §9); the error table maps every code to a UI meaning (§6–8). There are two error-body formats (main app `{"error"}`, risk `{"detail"}`) (register B6). |
| 9.5 Frontend configuration | COMPLETE | one public setting (the base URL); server secrets listed as never-frontend |
| 9.6 Integration guide | COMPLETE | `docs/frontend_backend_integration.md`, all 20 sections; examples are real replies |
| 9.7 Contract tests | COMPLETE | `tests/test_frontend_contract.py` (10 tests): spec drift, validity, operation set, security declaration, error envelopes, 30+ real replies validated against the schemas, and the Backend B values. CORS: `tests/test_backend_a_cors.py` (27). |
| 7.1 Authentication | BLOCKED BY EXTERNAL OWNER | No user authentication exists. Service key only; documented as a prototype gate. |
| 7.2 Authorisation | BLOCKED BY EXTERNAL OWNER | No ownership model. Any caller sees every payment, invoice, supplier and history, and may upload. |
| 7.3 Prototype limits | COMPLETE | documented in the guide, the OpenAPI scheme description and the architecture doc |
| 7.4 CORS | COMPLETE | `CBIQ_CORS_ORIGINS`, off by default, exact origins, no `*`, no credentials, GET/POST only, `X-Internal-Key` refused, preflight tested, no hard-coded production origin |

## What a frontend can build today

| Feature | Available |
|---|---|
| Quote comparison (USD, JPY; EUR when the snapshot allows) | Yes |
| Recording payments and moving their status | Yes |
| Statement upload (JSON) and the reconciliation view | Yes |
| Risk assessment, explanation and history | Only through a server-side component that holds the key, and history is lost on restart |
| Arrival dates | No endpoint |
| Resolving reviews | No endpoint |
| Releasing held payments | No endpoint |
| Login and per-user data | No |

## Verification commands

```
python -m pytest tests/test_frontend_contract.py tests/test_backend_a_cors.py -q   # 37 passed (3.11 and 3.13)
python scripts/export_openapi.py && git diff --exit-code docs/openapi             # no difference
```
