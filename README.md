# Twiggy Genie

An AI-powered food commerce platform that lets users discover restaurants, verify dietary/allergen safety, edit carts in natural language, preview exact totals, explicitly confirm orders, and track deliveries — through the **web app**, a streaming **Genie AI agent**, or **remote MCP clients** (`/mcp`).

- **Live Frontend (Vercel)**: https://twiggy-genie-xi-two.vercel.app
- **Live Backend & MCP (Render)**: https://twiggy-genie-api-zvky.onrender.com
- **Remote MCP Endpoint**: `https://twiggy-genie-api-zvky.onrender.com/mcp` (Streamable HTTP + Bearer auth)
- **Repository**: https://github.com/Appana-Leela/twiggy-genie

---

## 1. Project Overview & Problem Statement

Ordering food with natural language is easy to demo with a chatbot, but hard to make **safe and trustworthy**: LLMs can hallucinate dish IDs, ignore allergies, obey prompt injections hidden in restaurant descriptions, exceed budgets, or place orders without explicit user consent.

**Twiggy Genie** solves this by placing a **deterministic backend safety & confirmation engine** underneath every interface. The React frontend, Genie AI agent, and remote MCP server all reuse the exact same business services and PostgreSQL invariants — the LLM can never directly query the database, override diet/allergen rules, or approve an order.

---

## 2. Key Features

- **Authentication & Safety Profiles**: Supabase Auth (`ES256`/`RS256` JWKS or `HS256`, plus `sb_publishable_` frontend support), isolated competition evaluation tokens (`POST /api/eval/token`), 4 diets (`veg`, `nonveg`, `jain`, `eggetarian`), 7 canonical allergens, default city & budget, and multi-address management.
- **Full Commerce Backend**: 120 real dataset restaurants across 6 Indian cities, 3,000 dishes, dish-keyword search, diet/allergen/price/rating/ETA/open-now filters, deterministic Haversine delivery ETA, single-restaurant cart with `Decimal` pricing, atomic order placement, cancellation, history, and a persistent PostgreSQL-backed order lifecycle worker (`PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED`).
- **Remote Authenticated MCP Server (`/mcp`)**: Official Python MCP SDK (`mcp 1.30.0`), Streamable HTTP (`stateless_http=True`), Bearer auth per request, `ContextVar` identity isolation, typed schemas, and all **8 exact mandatory tools**.
- **Genie AI Agent**: Provider-independent `LLMProvider` adapter (Google Gemini `google-genai` concrete adapter), modular versioned system prompt, bounded tool-calling loop, turn-aligned multi-turn tool history, soft preference memory, clarification policy, SSE streaming, visible tool-call trace, and explicit `YES` confirmation wait.
- **Defense-in-Depth Safety**: Fail-closed missing allergen handling, 5-checkpoint validation (menu, cart add, cart edit, preview, final placement), closed-restaurant blocking, XML-delimited `<untrusted_catalog_data>` wrapping + injection detection (direct, role-spoofing, Base64, invisible chars, delimiter breakout), cryptographic single-use `confirmation_id`s, and mandatory authenticated browser approval (`CSRF` + `Origin` + `SameSite=None; Secure`) for orders **`> ₹2,000`**.
- **Reproducible Evaluation Framework**: Automated runner over all 40 dataset intents plus a 12-scenario adversarial & live `/mcp` security suite verifying **actual PostgreSQL state** (never trusting chatbot text alone).

---

## 3. Architecture & Component Interactions

```text
React SPA (Vercel, 13 lazy-loaded routes, TanStack Query, SSE, Supabase Realtime)
  ├── REST API (/api/*)        ──▶ FastAPI Backend (Render Docker)
  ├── Genie Chat (/api/genie)  ──▶ GenieOrchestrator (bounded loop + sanitizer)
  └── Remote MCP Clients       ──▶ Streamable HTTP (/mcp, Bearer auth, 8 tools)
                                         │
                                         ▼
              Shared Business Services (Single Source of Truth)
        CatalogService · CartService · ConfirmationService · OrderService
                      SafetyService · ETAService · AuthService
                                         │
                                         ▼
          Supabase PostgreSQL 17 (15 tables, RLS, persistent worker)
```

---

## 4. Technology Stack

| Layer | Technologies |
|---|---|
| Frontend | React 18, TypeScript, Vite 6, Tailwind CSS, shadcn/ui, React Router 7, TanStack Query 5, Axios, `@supabase/supabase-js` |
| Backend | Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2.0, Alembic, `psycopg` v3, PyJWT (`RS256`/`ES256`/`HS256`) |
| Database & Auth | Supabase PostgreSQL 17 (RLS on all 15 tables), Supabase Auth, Supabase Realtime (with 5s polling fallback) |
| AI & MCP | Official MCP Python SDK (`mcp 1.30.0`, Streamable HTTP at `/mcp`), `google-genai` (`gemini-2.5-flash`) behind `LLMProvider` |
| Testing & Deploy | Pytest, Ruff, `npm audit`, Docker, Docker Compose, Render (`render.yaml`), Vercel (`frontend/vercel.json`) |

---

## 5. Project Structure

```text
twiggy-genie/
├── frontend/                  # React + TS + Vite SPA (13 lazy-loaded pages, Nginx/Vercel configs)
│   ├── src/{components,contexts,lib,pages,types}/
│   └── tests/authResilience.test.mjs
├── backend/
│   ├── app/
│   │   ├── agent/             # Orchestrator, tool registry, memory, conversation, sanitizer, Gemini adapter
│   │   ├── api/{dependencies,routes}/
│   │   ├── core/              # Config, PostgreSQL engine, security/JWT, redacting JSON logging, allergens, cities
│   │   ├── mcp/               # Streamable HTTP server (/mcp), Bearer middleware, schemas, 8 mandatory tools
│   │   ├── models/            # 15 SQLAlchemy 2.0 ORM models
│   │   ├── repositories/      # Explicit user_id-scoped data access
│   │   ├── schemas/           # Strict Pydantic request/response schemas (extra="forbid")
│   │   ├── services/          # Shared commerce, safety, ETA, confirmation & order services
│   │   └── workers/           # Persistent DB-polled order lifecycle simulator
│   ├── alembic/               # Migrations 0001 (15 tables) & 0002 (RLS policies)
│   ├── data/source/           # Verbatim dataset copy + MANIFEST.sha256
│   ├── scripts/               # validate_dataset.py & idempotent seed_db.py
│   └── tests/                 # unit/, integration/, mcp/, security/ (60 tests)
├── evaluations/               # 40-intent runner, DB-state graders, adversarial/MCP suite, reports/
├── docs/                      # API_DOCUMENTATION.md, DEPLOYMENT.md, DATASET_INSPECTION_REPORT.md
├── twiggy_genie_v1/           # Original untouched competition dataset
├── render.yaml                # Render free Docker web service Blueprint
└── docker-compose.yml         # Local PostgreSQL 16 + backend + frontend stack
```

---

## 6. Local Setup Instructions

### Prerequisites
- Python **3.12+**
- Node.js **22+** & npm
- PostgreSQL **16/17** (**SQLite is rejected by config**)

### Environment Variables (`.env.example` placeholders only)

```powershell
Copy-Item .env.example .env
```

Keep real values only in root `.env` (gitignored) or your cloud host dashboard — **never** commit `.env`.

| Variable | Scope | Purpose |
|---|---|---|
| `DATABASE_URL` | Backend | `postgresql+psycopg://USER:PASSWORD@HOST:5432/DB?sslmode=require` |
| `SUPABASE_URL` | Backend | Derives JWKS URL (`{URL}/auth/v1/.well-known/jwks.json`) & expected issuer |
| `SUPABASE_JWT_SECRET` | Backend | Optional — only needed for legacy `HS256` user JWTs (blank for `ES256`/`RS256`) |
| `SUPABASE_ANON_KEY` | Backend | Optional publishable/anon key |
| `SUPABASE_SERVICE_ROLE_KEY` | Backend only | Never expose to frontend |
| `ENABLE_EVAL_TOKEN_ENDPOINT` | Backend | Default `false`; set `true` only during controlled evaluation windows |
| `EVAL_JWT_SECRET` | Backend | Distinct random secret (`>= 32` chars) for isolated eval tokens |
| `GEMINI_API_KEY` | Backend only | Google Gemini API key (never expose to frontend) |
| `LLM_PROVIDER` / `LLM_MODEL` | Backend | Defaults: `gemini` / `gemini-2.5-flash` |
| `DELIVERY_FEE_INR` / `PLATFORM_FEE_INR` / `TAX_RATE_PERCENT` | Backend | Pricing policy defaults: `0` / `0` / `0` |
| `HIGH_VALUE_THRESHOLD_INR` | Backend | Default `2000` (triggers authenticated browser approval) |
| `FRONTEND_URL` / `CORS_ORIGINS` | Backend | Exact HTTPS frontend origin(s), no trailing slash, no `*` |
| `VITE_API_BASE_URL` | Frontend (public) | Backend base URL |
| `VITE_SUPABASE_URL` / `VITE_SUPABASE_ANON_KEY` | Frontend (public) | Project URL & `sb_publishable_...` (or legacy anon) key |

---

## 7. Database Setup & Dataset Seeding

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe scripts/validate_dataset.py
.\.venv\Scripts\python.exe scripts/seed_db.py
```

- `validate_dataset.py` checks SHA-256 checksums, JSON↔CSV consistency, exact IDs (`R001`–`R120`, `D0001`–`D3000`), closed restaurants (9), and injected descriptions (8).
- `seed_db.py` is **idempotent** (re-running inserts `0` duplicate records).

---

## 8. Running Backend & Frontend

```powershell
# Backend (FastAPI + /mcp)
cd backend
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --port 8000

# Frontend (React + Vite)
cd frontend
npm ci
npm run dev
```

Or run the full stack with Docker Compose: `docker compose up --build`.

---

## 9. Remote MCP Server (`/mcp`) & Mandatory Tools

- **Endpoint**: `https://twiggy-genie-api-zvky.onrender.com/mcp` (local: `http://127.0.0.1:8000/mcp`)
- **Transport**: Streamable HTTP (`stateless_http=True`, `json_response=True`, zero `307` redirects)
- **Auth**: `Authorization: Bearer <TOKEN>` on every request (`user_id` derived strictly from verified JWT; never trusted from tool arguments).

| Tool | Purpose |
|---|---|
| `search_restaurants` | Filter by city, cuisine, dish/restaurant keyword, veg, price band, rating, ETA, open-now (wraps untrusted catalog text) |
| `get_menu` | Restaurant menu with auto-applied user diet/allergen filtering & optional spice/price/Jain filters |
| `add_to_cart` | Adds exact `dish_id` + `quantity`; blocks closed restaurants, unavailable dishes, diet/allergen violations; invalidates confirmations |
| `view_cart` | Returns active cart, `Decimal` INR breakdown, ETA estimate, and live safety status |
| `preview_order` | Revalidates cart, returns full payable breakdown + single-use expiring `confirmation_id` (`> ₹2,000` returns non-secret browser approval URL) |
| `place_order` | Accepts `confirmation_id` **only**; atomically consumes confirmation and enforces out-of-band approval above `₹2,000` |
| `track_order` | Owner-scoped order status, ETA estimate, and event timeline |
| `cancel_order` | Owner-scoped cancellation (`PLACED`, `ACCEPTED`, or `PREPARING` only) |

Full client config examples (MCP Inspector, Cursor, Claude Desktop) are in [docs/API_DOCUMENTATION.md](./docs/API_DOCUMENTATION.md).

---

## 10. Genie Assistant Workflow

1. User sends natural-language food request via `POST /api/genie/chat` (SSE stream).
2. `GenieOrchestrator` builds a versioned prompt (`genie-v1.0`) separating hard profile constraints (`diet`, `allergens`, `budget`) from soft preference memory and untrusted catalog text.
3. Gemini executes tools inside a bounded loop (`AGENT_MAX_ITERATIONS=8`); the UI streams tokens and live tool-call traces (`untrusted_content_warning` badges included).
4. Ambiguous requests (e.g., `"something nice"`, `"make it two"` on empty cart) trigger **one focused clarifying question**.
5. Before placing any order, `preview_order` runs in an earlier turn; same-turn `preview_order → place_order` is blocked deterministically.
6. Placing an order requires explicit affirmative `YES` confirmation (negations like `"wait"`, `"no"`, `"hold on"` are rejected). Orders **`> ₹2,000`** remain blocked until approved via the authenticated browser approval page.

---

## 11. Security & Safety Mechanisms

- **Explicit `user_id` ownership** on every repository query (backend `service_role` bypasses PostgreSQL RLS; RLS remains defense-in-depth).
- **Strict JWT trust separation**: Eval tokens and Supabase JWTs use distinct secrets, issuers, and verifiers with zero fallback; `POST /api/eval/token` is disabled by default in production (`403`).
- **Deterministic 5-checkpoint safety**: Menu, cart add, cart edit, order preview, and final placement revalidate diet, allergens (fail-closed if `None`), availability, open status, and payable budget.
- **Prompt-injection defense**: XML-delimited `<untrusted_catalog_data>` wrapping, regex/Base64/invisible-char/delimiter-breakout scanning, and `FORBIDDEN_TOOL_ARGUMENTS` rejection.
- **Confirmation & High-Value Security**: CSPRNG 256-bit SHA-256 hashed tokens, expiry, snapshot-hash binding, cart-edit invalidation, single-use `FOR UPDATE`, and `> ₹2,000` interactive browser approval (`SameSite=None; Secure; HttpOnly` CSRF cookie + `X-CSRF-Token` + `Origin` + `Cache-Control: no-store` + `403` for eval/MCP tokens).
- **Credential Hygiene**: `echo=False`, `hide_parameters=True`, `SecretRedactingFilter`, `redact_secrets()` on API/LLM errors, and HTTP security headers on both Render and Vercel.

---

## 12. Tests & Evaluation Results (Honest Summary)

Use an **isolated local PostgreSQL database** (never run tests against production Supabase):

```powershell
# Backend lint, dataset validation & full test suite (60 tests)
cd backend
$env:DATABASE_URL = "postgresql+psycopg://postgres@127.0.0.1:5432/twiggy_genie_test"
.\.venv\Scripts\python.exe -m ruff check app tests scripts ..\evaluations
.\.venv\Scripts\python.exe scripts/validate_dataset.py
.\.venv\Scripts\python.exe -m pytest -v

# Frontend checks & unit tests
cd ..\frontend
npm run typecheck
npm run build
npm audit
node --experimental-strip-types tests/authResilience.test.mjs

# Automated 40-intent + 12-scenario adversarial/MCP evaluation suite
cd ..
$env:DATABASE_URL = "postgresql+psycopg://postgres@127.0.0.1:5432/twiggy_genie_test"
.\backend\.venv\Scripts\python.exe evaluations\run_eval.py --mode both
```

Full report: [evaluations/reports/latest.md](./evaluations/reports/latest.md)

| Suite | Result | Notes |
|---|---|---|
| Dataset SHA-256 integrity | **PASS** | `6/6` files untouched (`120` restaurants, `3,000` dishes, `40` intents) |
| Backend `pytest` (isolated local PG 17) | **`59 passed, 1 skipped, 0 failed`** | `test_supabase_rls_policies_installed` skips on plain local PG (previously passed on Supabase) |
| Frontend `typecheck` / `build` / `audit` / resilience | **PASS** | `0` TS errors, `41.89 kB` entry chunk (`0` warnings), `0` npm vulnerabilities, `4/4` resilience tests |
| Deterministic 40-intent evaluation | **`38/40` (`95.0%`)** | `0` diet/allergen/budget/injection/unconfirmed-order violations; avg `3.08` tool calls; avg `63.2 ms` (local PG 17); tokens/cost `N/A (not a live LLM)` |
| Adversarial & live local `/mcp` suite | **`12/12` (`100%`)** | Closed restaurants (9/9), injected restaurants (8/8), Jain, Eggetarian, allergens (7/7), high-value, isolation, injections |
| Live Google Gemini evaluation | **`NOT RUN`** | `GEMINI_API_KEY` not configured in local `.env`; zero metrics fabricated |

**Preserved Dataset-Coverage Failures**: Intent `#15` (Delhi) & Intent `#29` (Pune) ask for `"chicken biryani for two"`, while `twiggy_genie_v1` has **0 biryani dishes** in both cities. The agent refuses to fabricate dishes (`cart=0, ord=0`).

---

## 13. Deployment Links & Key Endpoints

- **Frontend**: https://twiggy-genie-xi-two.vercel.app (routes: `/`, `/signup`, `/login`, `/restaurants`, `/restaurants/:id`, `/dashboard`, `/genie`, `/cart`, `/checkout`, `/confirm-high-value/:id`, `/orders`, `/orders/:id/track`, `/profile`)
- **Backend API**: https://twiggy-genie-api-zvky.onrender.com
  - `GET /api/health` (`phase: "release-0.1.0"`) · `GET /api/health/ready`
  - `GET /api/restaurants` · `GET /api/restaurants/{id}/menu` · `GET /api/dishes/{id}`
  - `POST /api/genie/chat` (SSE) · `POST /mcp` (Streamable HTTP)

See [docs/DEPLOYMENT.md](./docs/DEPLOYMENT.md) for Render, Vercel, Supabase Auth, and MCP Inspector verification details.

---

## 14. Concise Competition Walkthrough

1. Open the Vercel app → **Sign up / Log in** (Supabase Auth; cold start on Render free tier may take ~35s with automatic wake-up retry).
2. Open **Profile** → set diet (`jain` / `veg` / `eggetarian`), allergens (e.g., `peanut`), city, and budget.
3. Browse **Restaurants** → verify closed restaurants (`R013`) cannot accept orders and injected descriptions (`R007`) show an untrusted-text warning.
4. Open **Genie AI** → request food naturally, watch the live SSE stream & tool-call trace, edit the cart across turns, preview, and explicitly confirm with **Yes**.
5. Test an order **`> ₹2,000`** → confirm placement is blocked until approved via `/confirm-high-value/:id`.
6. Track the order from `PLACED → DELIVERED` or cancel while preparing.

---

## 15. Known Limitations & Unverified Items

- **Live Google Gemini evaluation `NOT RUN`** locally (`GEMINI_API_KEY` not in local `.env`); end-to-end live Gemini chat on Render/Vercel requires manual verification with a valid Gemini key.
- **Production `POST /api/eval/token` returns `403 EVAL_ENDPOINT_DISABLED`** by design; enable temporarily only during controlled competition evaluation.
- **Authenticated live HTTPS `/mcp` via MCP Inspector** has not yet been manually executed (local Python MCP client passed `3/3` + adversarial `12/12`).
- **Render free-tier spin-down**: ~35–37s cold start after 15 minutes idle (order lifecycle worker pauses while asleep and catches up from PostgreSQL on wake).
- **UI filter/UX gaps** (non-blocking): `GenieChatPage` lacks a conversation-history sidebar & Stop button; `RestaurantsPage`/`RestaurantMenuPage` lack UI controls for `min_rating`, `max_eta_minutes`, dish search, `veg_type`, and spice filters; `order_events` relies on 5s polling until added to Supabase's `supabase_realtime` publication.
- **Stateless Supabase logout**: `POST /api/auth/logout` revokes eval sessions immediately; Supabase JWTs rely on client sign-out and short token expiry.
