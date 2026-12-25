# Twiggy Genie

Production-oriented AI-powered food commerce platform built with **React + TypeScript + Vite + Tailwind CSS + shadcn/ui**, **FastAPI + SQLAlchemy 2.0 + Alembic**, **Supabase PostgreSQL (Auth, RLS, Realtime)**, **Remote MCP Server (`/mcp`, Streamable HTTP)**, and **Google Gemini** behind a provider-independent `LLMProvider` adapter.

> **Current Status**: **Phases 0–9 Complete & Phase 10 Packaging Complete** (`NOT READY FOR PRODUCTION` until live cloud deployment, Supabase Auth keys, `GEMINI_API_KEY`, live browser E2E, and deployed HTTPS MCP Inspector checks are completed — see [Remaining Limitations](#remaining-limitations--release-blockers)).

---

## Architecture

```text
React Frontend (13 lazy-loaded routes, TanStack Query, SSE, Supabase Realtime)
   ├── REST API (/api/*)        ──▶ FastAPI Commerce Backend ──▶ Shared Services ──▶ Supabase PostgreSQL (15 tables + RLS)
   ├── Genie Chat (/api/genie)  ──▶ GenieOrchestrator (bounded loop + sanitizer) ──▶ Shared Services
   └── Remote MCP Clients       ──▶ Streamable HTTP (/mcp, Bearer auth, 8 tools) ──▶ Shared Services
```

- **Single source of truth for ordering**: REST routes, Genie AI Agent, and all 8 MCP tools reuse the exact same business services (`CatalogService`, `CartService`, `ConfirmationService`, `OrderService`, `SafetyService`, `ETAService`).
- **Security invariants**: Explicit `user_id` ownership on every repository query (since `service_role` bypasses PostgreSQL RLS), isolated Eval JWT vs Supabase JWT secrets, cryptographic single-use `confirmation_id`s bound to cart version & snapshot hash, mandatory authenticated browser approval (`CSRF` + `Origin` + interactive session) for orders **`> ₹2,000`**, untrusted catalog XML delimiters + injection detector, and secret-redacting structured logs (`echo=False`, `hide_parameters=True`).

### Documentation Index
- [ARCHITECTURE.md](./ARCHITECTURE.md)
- [IMPLEMENTATION_PLAN.md](./IMPLEMENTATION_PLAN.md)
- [REQUIREMENTS_TRACEABILITY.md](./REQUIREMENTS_TRACEABILITY.md)
- [docs/DATASET_INSPECTION_REPORT.md](./docs/DATASET_INSPECTION_REPORT.md)
- [docs/API_DOCUMENTATION.md](./docs/API_DOCUMENTATION.md)
- [docs/DEPLOYMENT.md](./docs/DEPLOYMENT.md)
- [evaluations/reports/latest.md](./evaluations/reports/latest.md)

---

## Prerequisites

- **Python 3.12+**
- **Node.js 22+** & npm
- **PostgreSQL 16/17** (Supabase Cloud primary; local PostgreSQL supported via Docker Compose — **SQLite is rejected**)
- **Docker Desktop** *(optional locally; used for container builds and cloud Blueprints)*

---

## Local Setup

### 1. Environment Variables
Copy `.env.example` to `.env` and fill in your values (never commit `.env`):

```powershell
Copy-Item .env.example .env
```

Key variable groups:
- **Database**: `DATABASE_URL` (`postgresql+psycopg://USER:PASSWORD@HOST:5432/postgres?sslmode=require`)
- **Supabase Auth (backend)**: `SUPABASE_URL`, `SUPABASE_ANON_KEY`, `SUPABASE_JWT_SECRET` (or `SUPABASE_JWKS_URL`), `SUPABASE_SERVICE_ROLE_KEY` *(backend-only!)*
- **Eval Tokens (isolated)**: `ENABLE_EVAL_TOKEN_ENDPOINT` (`false` by default), `EVAL_JWT_SECRET` (distinct, `>= 32` chars)
- **Pricing (defaults `0/0/0/2000`)**: `DELIVERY_FEE_INR`, `FREE_DELIVERY_THRESHOLD_INR`, `PLATFORM_FEE_INR`, `TAX_RATE_PERCENT`, `HIGH_VALUE_THRESHOLD_INR`
- **LLM Adapter**: `LLM_PROVIDER=gemini`, `LLM_MODEL=gemini-2.5-flash`, `GEMINI_API_KEY` *(backend-only!)*
- **Frontend (public only)**: `VITE_API_BASE_URL`, `VITE_SUPABASE_URL`, `VITE_SUPABASE_ANON_KEY`

### 2. Backend, Migrations & Idempotent Dataset Seeding
Original competition files stay untouched in `twiggy_genie_v1/` (SHA-256 verified copy in `backend/data/source/MANIFEST.sha256`).

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe scripts/validate_dataset.py
.\.venv\Scripts\python.exe scripts/seed_db.py
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --port 8000
```

Health checks:
- `GET http://localhost:8000/api/health` — liveness (`200 OK`)
- `GET http://localhost:8000/api/health/ready` — DB readiness (`200` when connected, `503` otherwise)

### 3. Frontend (React + Vite + TypeScript)
```powershell
cd frontend
npm ci
npm run dev
```

Production build & audit:
```powershell
npm run typecheck
npm run build
npm audit
```

---

## Evaluation Token & Remote MCP Connection

When `ENABLE_EVAL_TOKEN_ENDPOINT=true` with a strong `EVAL_JWT_SECRET`:

```powershell
Invoke-RestMethod -Method Post -Uri "http://localhost:8000/api/eval/token" `
  -ContentType "application/json" `
  -Body '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}'
```

Connect any MCP client (MCP Inspector, Cursor, Claude Desktop) to:
- **Endpoint**: `http://localhost:8000/mcp` (or `https://<api-host>/mcp` in production)
- **Transport**: `Streamable HTTP`
- **Header**: `Authorization: Bearer <TOKEN>`
- **Mandatory Tools (8)**: `search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`, `track_order`, `cancel_order`

Full client config examples live in [docs/API_DOCUMENTATION.md](./docs/API_DOCUMENTATION.md) and [docs/DEPLOYMENT.md](./docs/DEPLOYMENT.md).

---

## Tests & Evaluation Commands

```powershell
# Backend lint & test suite
cd backend
.\.venv\Scripts\python.exe -m ruff check app tests scripts ..\evaluations
.\.venv\Scripts\python.exe -m pytest -v

# Phase 9 evaluation runner (all 40 intents + 12 adversarial/live-MCP checks)
cd ..
.\backend\.venv\Scripts\python.exe evaluations\run_eval.py --mode both

# Live Gemini evaluation only (requires GEMINI_API_KEY in .env)
.\backend\.venv\Scripts\python.exe evaluations\run_eval.py --mode gemini --skip-adversarial
```

---

## Verified Phase 9 Evaluation Results (Honest Summary)

Full report: [evaluations/reports/latest.md](./evaluations/reports/latest.md)

| Suite | Result | Details |
|---|---|---|
| Dataset SHA-256 integrity | **PASS** | 6/6 files verified untouched (`120` restaurants, `3,000` dishes, `40` intents) |
| Deterministic 40-intent suite (`GenieOrchestrator` + real Supabase PostgreSQL) | **`38/40` (`95.0%`)** | `0` diet violations, `0` allergen violations, `0` budget violations, `0` prompt-injection failures, `0` unauthorized/unconfirmed orders; avg `3.08` tool calls, avg `5191.2 ms`. Tokens/cost: `N/A (not a live LLM)` |
| Adversarial & live `/mcp` security suite | **`12/12` (`100%`)** | All 9 closed restaurants, all 8 injected restaurants, Jain, Eggetarian, all 7 allergens, cart-edit invalidation + `> ₹2,000` MCP block + eval-token approve `403`, cross-user isolation, unavailable/fail-closed allergen, fee+tax budget, encoded/delimiter/role-spoof injections, forbidden tool args, same-turn `preview→place_order` block |
| Live Google Gemini evaluation | **`NOT RUN`** | `GEMINI_API_KEY` not configured in `.env`; zero metrics fabricated |

**Preserved Dataset-Coverage Failures (grader not weakened)**:
- **Intent #15 (Delhi, `"chicken biryani for two"`)** & **Intent #29 (Pune, `"chicken biryani for two"`)**: `twiggy_genie_v1` contains **0 biryani dishes** in both Delhi (`R093` is Street Food) and Pune. The agent refused to invent fake biryani dishes (`cart=0, ord=0`).

---

## Deployment

Use `render.yaml` (`backend/Dockerfile`) for FastAPI + `/mcp` and `frontend/vercel.json` (or multi-stage `frontend/Dockerfile` with Nginx) for the React SPA. See step-by-step HTTPS, Supabase, SSE, and MCP Inspector instructions in [docs/DEPLOYMENT.md](./docs/DEPLOYMENT.md).

---

## Remaining Limitations & Release Blockers

1. **No live cloud deployment executed in this workspace**: `docker`, `gh`, `vercel`, `railway`, and `flyctl` are not installed, and `.git` has no remote configured yet.
2. **Live Supabase Auth & Realtime not yet live-tested**: `SUPABASE_URL`, `SUPABASE_ANON_KEY`, `SUPABASE_JWT_SECRET`, `VITE_SUPABASE_URL`, and `VITE_SUPABASE_ANON_KEY` are not yet set in `.env`.
3. **Live Google Gemini evaluation `NOT RUN`**: `GEMINI_API_KEY` is not yet set in `.env`.
4. **External MCP Inspector against deployed HTTPS `/mcp` pending**: Automated Python MCP client (`streamablehttp_client`) passed against live local Uvicorn `/mcp`; manual MCP Inspector / Cursor / Claude Desktop test against the deployed HTTPS URL remains pending.
5. **Automated browser E2E (Playwright) not yet executed**: Build, typecheck, secret scan, and backend regressions passed; end-to-end browser flows require live Supabase Auth + API host.
6. **Non-blocking upstream deprecation warnings**: `StarletteDeprecationWarning` (`httpx` vs `httpx2` in `TestClient`) and `mcp 1.30.0` `streamable_http_client` rename warning.
