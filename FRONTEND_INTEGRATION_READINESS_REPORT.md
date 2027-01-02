# Frontend integration readiness report

Date: 2027-01-02. Branch `fullstack/completion` (local, not pushed), built on
`backend/completion` (GitHub `c2128d0`). Synthetic data only.

## Classification

| Use | Status |
|---|---|
| The frontend in `frontend/` against a **local** backend (`docs/local_demo.md`) | COMPLETE WITH DOCUMENTED LIMITATION |
| Any deployment reachable by other people or real users | BLOCKED BY EXTERNAL OWNER: no user authentication or authorisation (register P1, P2) |

## What exists now

| Item | Status | Evidence |
|---|---|---|
| React + Vite + TypeScript app, 8 screens | COMPLETE | `frontend/src/screens/`. Every value shown comes from an API reply; there is no mock data |
| Typed client from OpenAPI | COMPLETE | `frontend/src/api/schema.d.ts`; `npm run check:api` fails if it is stale |
| Central client (base URL, timeouts, both error envelopes, safe retries) | COMPLETE | `frontend/src/api/client.ts`, `errors.ts`; 41 vitest tests |
| Service key kept off the browser | COMPLETE WITH DOCUMENTED LIMITATION | `frontend/server/proxy.mjs`, loopback only; the E2E test checks every request and reply, and the bundle (no maps, no key). It is not authentication |
| Arrival dates | COMPLETE | `GET /arrival-estimates` (Backend A) |
| Risk history that survives restarts | COMPLETE WITH DOCUMENTED LIMITATION | `CBIQ_RISK_DB_PATH` (Backend B, for owner review); retention undecided |
| Statement upload | COMPLETE | CSV in the browser → JSON lines; `Idempotency-Key` (Backend C, for owner review) |
| Resolving reviews, releasing held payments | NOT STARTED (by design) | contracts not approved; proposals in `docs/backend_c_decision_proposals.md` |
| Login and per-user data | BLOCKED BY EXTERNAL OWNER | P1, P2 |

## Verification

```bash
(cd frontend && npm run typecheck && npm run lint && npm test && npm run check:api && npm run build)
```

```bash
(cd frontend && PYTHON="$(command -v python)" npm run e2e)
```

The E2E run uses 12 Playwright tests against real servers: the backend, the proxy, a proxy
whose backend is down, and a proxy with a wrong key.
