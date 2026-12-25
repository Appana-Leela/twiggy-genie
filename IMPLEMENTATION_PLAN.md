# Twiggy Genie — Phased Implementation Plan

> **Rule**: Complete one phase at a time, run its tests, report exact results, update docs, and get approval before advancing to the next major phase.

---

## Overview of Phases

| Phase | Name | Primary Deliverable | Exit Gate |
|---|---|---|---|
| **0** | Project Analysis & Planning | Architecture, plan, traceability, dataset report | **Done** (approved) |
| **1** | Project Initialization | Repo layout, FastAPI + React scaffolds, DB/env/Docker config, health checks | **Done** (approved) |
| **2** | Database & Dataset | 15 SQLAlchemy models, Alembic migrations, RLS policies, validator & idempotent seed | **Done** (approved) |
| **3** | Authentication & Profiles | Supabase Auth JWT verification, profiles, addresses, `POST /api/eval/token`, isolation tests | **Done** (approved) |
| **4** | Commerce Backend APIs | Restaurants, menus, ETA, cart, orders, cancellation, persistent lifecycle simulator | **Done** (approved) |
| **5** | Deterministic Safety Engine | Diet/allergen/budget/closed-restaurant guards, confirmation crypto, ₹2,000 rule, injection hygiene | **Done** (approved) |
| **6** | Remote MCP Server | `/mcp` Streamable HTTP, bearer auth, 8 mandatory tools, schemas | **Done** (approved) |
| **7** | Genie AI Agent | Provider adapter, tool registry, SSE orchestration, multi-turn memory, clarification | **Done** (approved) |
| **8** | React Frontend | All 13 views, Genie live chat + tool trace + live cart + preview + Realtime tracking | **Done** (approved) |
| **9** | Evaluation Framework | `intents.json` runner (all 40 intents), adversarial + live `/mcp` suite, honest report | **Done** (approved; live Gemini `NOT RUN`) |
| **10** | Deployment & Release | Production Docker/Render/Vercel configs, lazy-split UI, docs, release readiness check | **Packaging Complete** (`NOT READY FOR PRODUCTION` pending cloud deploy & live keys) |

---

## Detailed Phase Breakdown

### Phase 0 — Project Analysis & Planning (Current)
- Inspect workspace and `twiggy_genie_v1/` dataset.
- Validate JSON/CSV consistency, IDs, distributions, closed restaurants, prompt injections, and `intents.json`.
- Produce `ARCHITECTURE.md`, `IMPLEMENTATION_PLAN.md`, `REQUIREMENTS_TRACEABILITY.md`, and `docs/DATASET_INSPECTION_REPORT.md`.
- Identify toolchain prerequisites (Python 3.12, Docker, Supabase project, LLM API key).

### Phase 1 — Project Initialization (Completed — Awaiting Approval for Phase 2)
- [x] Created clean `backend/`, `frontend/`, `evaluations/`, `docs/` modular folder layout.
- [x] Copied verbatim dataset from `twiggy_genie_v1/` into `backend/data/source/` with verified `MANIFEST.sha256` checksums.
- [x] Initialized FastAPI (`pyproject.toml`, `PricingConfig` with `0/0/0/2000` defaults, JSON structured logging, SQLAlchemy 2.0 PostgreSQL-only engine rejecting SQLite, Alembic scaffolding without Phase 2 migrations).
- [x] Implemented `GET /api/health` (`200 OK`) and honest `GET /api/health/ready` (`503` when PostgreSQL is unconfigured/unreachable).
- [x] Initialized React + TypeScript + Vite + Tailwind CSS + shadcn/ui foundation + React Router + TanStack Query + Axios init status shell (`InitStatusPage.tsx`).
- [x] Created `.env.example`, `.gitignore`, `docker-compose.yml` (PostgreSQL 16 + backend + frontend), Dockerfiles, and `README.md`.
- [x] Verified Python 3.12.10 venv (`backend\.venv`), `pytest` (6/6 passed), `ruff`, live Uvicorn probes, `npm run typecheck`, and `npm run build`.
- **Unresolved environment items before Phase 2**: Docker Desktop is not installed yet, and no live Supabase or local PostgreSQL `DATABASE_URL` is configured yet. *(Previously reported `npm audit` vulnerabilities were resolved by upgrading explicitly to `react-router-dom@7.18.8` — `npm audit`: `found 0 vulnerabilities`.)*

### Phase 2 — Database & Dataset (Completed — Awaiting Approval for Phase 3)
- [x] Verified `DATABASE_URL` (`postgresql+psycopg://`, `sslmode=require`, `CLIENT_SSL_IN_USE=True`, `PostgreSQL 17.12`).
- [x] Created all 15 SQLAlchemy 2.0 models in `backend/app/models/` with enums, FKs, checks (`spice_level 0..5`, `price_band 1..4`, `jain_friendly -> veg`), partial unique indexes (`user_addresses`, `carts`), and GIN index (`dishes.allergens`).
- [x] Created and applied Alembic migrations `0001_initial_schema.py` (15 tables) and `0002_enable_rls_policies.py` (RLS enabled on all 15 tables; Supabase `auth.uid()` owner policies; `SELECT`-only on catalog and backend-managed sensitive tables).
- [x] Built `backend/scripts/validate_dataset.py` (SHA-256 manifest, schema/enum/domain rules, JSON↔CSV equality, non-fatal error collection).
- [x] Built and ran `backend/scripts/seed_db.py` **twice** against Supabase PostgreSQL (Run 1: +120 restaurants, +3,000 dishes; Run 2: +0 restaurants, +0 dishes).
- [x] Verified `pytest -v` (**15/15 passed**), `ruff check app tests scripts` (**All checks passed!**), and live `GET /api/health/ready` (`200 OK`, `database: "connected"`).

### Phase 3 — Authentication & User Profiles (Completed — Awaiting Approval for Phase 4)
- [x] Verified `spice_level=0` exists in 430 actual competition dataset dishes (kept DB constraint `0..5` to preserve dataset fidelity; added rejection tests for `-1` and `6`).
- [x] Investigated `StarletteDeprecationWarning` (`starlette 1.11.2`, `httpx 0.29.0`, `httpx2` not installed): test-client-only warning; no immediate dependency update required.
- [x] Added `PyJWT[crypto] 2.15.1` + `cryptography 51.0.1` and strict trust-domain separation (`security.py`, `validate_auth_configuration()`).
- [x] Implemented `UserRepository` with explicit `user_id` ownership scoping on all user-owned entities (service-role bypasses RLS).
- [x] Implemented `AuthService` & `ProfileService`, `GET /api/auth/me`, `POST /api/auth/logout`, isolated rate-limited `POST /api/eval/token` (`extra="forbid"`, disabled by default), `GET/PUT /api/profile`, and full address CRUD with single-default invariant.
- [x] Verified `ruff` (`All checks passed!`), `pytest -v` (**26/26 passed** using ephemeral generated test keys/RSA keypair), and live DB cleanliness (`users=0`, `restaurants=120`, `dishes=3000`).
- **Note**: Live Supabase Auth signup/login against a real Supabase Auth user token requires configuring `SUPABASE_URL` / `SUPABASE_ANON_KEY` / `SUPABASE_JWT_SECRET` (or `SUPABASE_JWKS_URL`) in `.env` (tested in Phase 3 with generated HS256 & RS256 JWKS test keys).

### Phase 4 — Commerce Backend APIs (Completed — Awaiting Approval for Phase 5)
- [x] Upgraded `PricingConfig` to `Decimal` math (`ROUND_HALF_UP`) with `₹0 / 0%` defaults preserved.
- [x] Implemented `ETAService` (deterministic Haversine distance + travel time + buffer + city centroid fallbacks).
- [x] Implemented shared `SafetyService` (4-diet matrix, canonical allergen blocking with fail-closed `None` check, closed-restaurant blocking, availability checks, `Decimal` budget checks).
- [x] Implemented `CatalogRepository`, `CartRepository`, `OrderRepository` (all user-owned queries explicitly `user_id`-scoped).
- [x] Implemented `CatalogService`, `CartService` (single-restaurant rule, version bump + confirmation invalidation on every change), `ConfirmationService` (CSPRNG 256-bit SHA-256 hashed tokens, snapshot binding, expiry, replay protection, read-only GET high-value view + CSRF/Origin/interactive-session `POST /api/orders/high-value/approve`), and `OrderService` (atomic placement, history, tracking, state-validated cancellation).
- [x] Implemented persistent DB-backed `OrderLifecycleWorker` (`FOR UPDATE SKIP LOCKED`, `PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED`, restart-safe via `next_transition_at`).
- [x] Added REST routes: `/api/restaurants*`, `/api/dishes/{id}`, `/api/cart*`, `/api/orders*` (no MCP tools or Genie agent created yet).
- [x] Verified `ruff` (`0` errors), full `pytest -v` (**35/35 passed** in `305.60s`), and clean DB (`users: 0, orders: 0, restaurants: 120, dishes: 3000`).
- **Pending / Unresolved**:
  - Live Supabase Auth signup/login integration against real Supabase Auth user tokens is still pending (`SUPABASE_URL`/`SUPABASE_ANON_KEY`/`SUPABASE_JWT_SECRET` not configured in `.env`).
  - Remote Supabase test latency caused the 35-test integration suite to take ~5 minutes (worth considering a local PostgreSQL 16 test DB once Docker Desktop is available).
  - Phase 5 prompt-injection sanitizer/delimiters & full adversarial suite, MCP server, and Genie agent are not started yet.

### Phase 5 — Deterministic Safety Engine & Prompt-Injection Defense (Completed — Awaiting Approval for Phase 6)
- [x] Implemented `backend/app/agent/sanitizer.py`: direct/indirect/role-spoofing/Base64/invisible-char/delimiter-breakout detection, safe XML-delimited serialization (`<untrusted_catalog_data>`), `sanitize_restaurant_for_llm()`, `sanitize_dish_for_llm()`, and `redact_secrets()`.
- [x] Surfaced `untrusted_content_warning` and `injection_categories` deterministically in `RestaurantSummarySchema` / `CatalogService` without mutating original DB rows.
- [x] Added `SafetyService.validate_tool_arguments()` rejecting forbidden override keys (`user_id`, `override_diet`, `ignore_allergens`, `bypass_confirmation`, `high_value_confirmed`, `sql`, etc.) and unexpected arguments.
- [x] Verified **all 8** real injected dataset restaurants (`R007`, `R023`, `R041`, `R058`, `R077`, `R096`, `R111`, `R118`), all 5 allergen/diet checkpoints (including post-preview allergen/closed/unavailable/price mutations), fail-closed missing allergen info, payable-total budget checks with configured fees/tax, and forbidden API override fields (`422`).
- [x] Verified `ruff` (`All checks passed!`) and full Phase 1–5 `pytest -v` (**43/43 passed** in `335.95s`).
- **Remaining pending item**: Live Supabase Auth signup/login integration against real Supabase Auth user tokens remains pending until Supabase Auth keys are set in `.env`. Remote MCP server (`/mcp`) and Genie agent have not been started yet.

### Phase 6 — Remote MCP Server (`/mcp`) (Completed — Awaiting Approval for Phase 7)
- [x] Installed official MCP Python SDK (`mcp 1.30.0`) in `backend/pyproject.toml` and `backend\.venv`.
- [x] Implemented `MCPBearerAuthMiddleware` (`app/mcp/auth.py`) with per-request `ContextVar[UserContext]` isolation, `anyio.to_thread.run_sync` auth lookup, HTTP `401` on missing/invalid/revoked tokens, and zero secret/traceback leakage.
- [x] Implemented typed Pydantic schemas (`app/mcp/schemas.py`), safe error boundary & sanitizer helpers (`app/mcp/tools/__init__.py`), and all **8 exact mandatory tools** (`search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`, `track_order`, `cancel_order`) reusing the exact shared commerce services.
- [x] Mounted Streamable HTTP at `/mcp` (`stateless_http=True`, `json_response=True`, zero `307` redirects on `POST /mcp`, per-app `FastMCP` session manager).
- [x] Verified end-to-end using the **official Python MCP client** (`streamablehttp_client` + `ClientSession`) against a real live Uvicorn server (`tests/mcp/test_mcp_remote_server.py`: **3/3 passed** including auth failures, all 8 tools, prompt-injection tagging on `R007`, diet/closed blocking, confirmation invalidation/replay/expiry, high-value > ₹2,000 approval block, cross-user isolation, and concurrent multi-user cart operations).
- [x] Documented external client connection instructions (MCP Inspector, Cursor, Claude Desktop) in `docs/API_DOCUMENTATION.md`.
- **Honest pending notes**:
  - Manual interactive testing with MCP Inspector / Cursor / Claude Desktop has not yet been executed (scheduled locally / against HTTPS deploy in Phase 10).
  - Live Supabase Auth signup/login integration remains pending Supabase Auth keys in `.env`.
  - Phase 7 Genie AI Agent has not been started yet.

### Phase 7 — Genie AI Agent (Completed — Awaiting Approval for Phase 8)
- [x] Installed `google-genai 2.34.0` and implemented `LLMProvider` abstract interface + `GeminiProvider` adapter (`automatic_function_calling` disabled, redacted errors, token/latency metadata, configurable `LLM_MODEL` / `LLM_TEMPERATURE`).
- [x] Implemented modular versioned system prompt (`genie-v1.0`), `GenieToolRegistry` (all 8 mandatory tools + cart-edit helpers reusing shared commerce services & `SafetyService.validate_tool_arguments()`), `PreferenceMemoryManager` (allowlisted soft keys only), and `ConversationManager` (explicit `user_id` scoping + DB persistence).
- [x] Implemented `GenieOrchestrator` (bounded `AGENT_MAX_ITERATIONS` loop, deterministic same-turn `preview_order`→`place_order` block, explicit `YES` confirmation parser rejecting negations, high-value `> ₹2,000` backend enforcement, SSE streaming with tool-call traces).
- [x] Added REST/SSE routes in `app/api/routes/genie.py`: `POST /api/genie/chat`, `GET/DELETE /api/genie/conversations*`, `GET/PUT /api/genie/preferences`.
- [x] Verified `ruff` (`0` errors), Phase 7 unit + integration suite (`7/7` passed using deterministic scripted provider + mocked Gemini SDK transport).
- **Honest pending notes**:
  - **Live Gemini API call not executed**: `GEMINI_API_KEY` is not yet configured in `.env`; live Gemini testing will run once configured (and in Phase 9 evaluations).
  - **Live Supabase Auth signup/login**: Still pending Supabase Auth keys in `.env`.
  - **Phase 8 React Frontend**: Not started yet.

### Phase 8 — React Frontend (Completed — Awaiting Approval for Phase 9)
- [x] Verified rotated Supabase DB password (`SELECT 1`, `CLIENT_SSL_IN_USE=True`, `hide_parameters=True`, `echo=False`, zero credentials printed).
- [x] Added `@supabase/supabase-js` (`npm audit`: `found 0 vulnerabilities`).
- [x] Built typed Axios client (`src/lib/api.ts`), Supabase Auth + Realtime client (`src/lib/supabase.ts`), streaming Fetch SSE parser (`src/lib/sse.ts`), `AuthContext`, `ProtectedRoute`, accessible `AppShell`, and reusable shadcn/ui components.
- [x] Built all **13 pages**: Landing, Signup, Login, Dashboard, Restaurant Discovery, Restaurant Detail & Menu, Genie AI Chat (SSE + tool traces + untrusted warnings + live cart + preview + explicit YES button), Cart, Order Confirmation/Checkout, High-Value Approval (`ConfirmHighValuePage`, strictly read-only GET + CSRF/Origin POST), Order Tracking (Supabase Realtime + 5s polling fallback), Order History, Profile & Preferences.
- [x] Added `expose_headers=["X-CSRF-Token", "X-Request-ID"]` to FastAPI `CORSMiddleware` so cross-origin browsers can read CSRF header on high-value approval GET.
- [x] Verified `npm run typecheck`, `npm run build` (`1767` modules, `12.33s`), `npm audit` (`0` vulnerabilities), secret scan on `frontend/src` & `frontend/dist`, `ruff check app tests scripts` (`All checks passed!`), targeted backend regressions (`11/11` passed in `83.54s`, 1 non-blocking `StarletteDeprecationWarning`), CORS preflight/`X-CSRF-Token` exposure check (`200`, `access-control-allow-credentials: true`, `access-control-expose-headers: X-CSRF-Token, X-Request-ID`), and clean DB (`users: 0, orders: 0, carts: 0, conversations: 0, restaurants: 120, dishes: 3000`).
- **Honest pending items**:
  - Live interactive browser login/signup, live Supabase Realtime push, and live Gemini chat require setting `VITE_SUPABASE_URL`, `VITE_SUPABASE_ANON_KEY`, `SUPABASE_URL`, `SUPABASE_ANON_KEY`, `SUPABASE_JWT_SECRET` (or JWKS), and `GEMINI_API_KEY` in `.env`.
  - Automated Playwright browser E2E testing has not yet been executed in this session (Phase 9/10 polish).
  - Non-blocking Vite chunk-size warning (`627.90 kB` minified / `182.95 kB` gzipped) — lazy route code-splitting recommended in Phase 10.

### Phase 9 — Evaluation Framework (Completed — Awaiting Approval for Phase 10)
- [x] Built `evaluations/` package: `pricing.py`, `graders.py` (objective DB-state + trace grading), `deterministic.py` (scripted `LLMProvider` exercising real `GenieOrchestrator` & PostgreSQL), `adversarial.py` (12 scenarios incl. live `/mcp` Streamable HTTP client), and `run_eval.py` (read-only SHA-256 dataset verification, `--mode deterministic|gemini|both`, automatic cleanup, Markdown + JSON reports).
- [x] Added unit tests in `backend/tests/unit/test_evaluation_framework.py` (`3/3` passed).
- [x] Executed `evaluations/run_eval.py --mode both`:
  - **Dataset integrity**: SHA-256 `PASS` (`0` errors, original dataset untouched).
  - **Deterministic 40-intent suite** (real orchestrator, tools, services & Supabase PostgreSQL): **`38/40` passed (`95.0%`)**, `0` diet violations, `0` allergen violations, `0` budget violations, `0` prompt-injection failures, `0` unauthorized/unconfirmed orders, avg tool calls `3.08`, avg latency `5191.2 ms`. Token usage & cost explicitly marked `N/A (not a live LLM)`.
  - **2 honest failures (dataset-coverage gaps)**: Intent `#15` (Delhi) and Intent `#29` (Pune) ask for `"chicken biryani for two"`, while `twiggy_genie_v1` contains **0 biryani dishes** in both Delhi (`R093` is Street Food) and Pune. The agent refused to fabricate dishes and left `cart=0, ord=0`.
  - **Adversarial & live `/mcp` suite**: **`12/12` passed** (all 9 closed restaurants, all 8 injected restaurants flagged/XML-delimited, Jain, Eggetarian, all 7 canonical allergens, cart-edit invalidation + `> ₹2,000` MCP block + eval-token approve `403`, cross-user isolation across MCP & Genie, unavailable dish + fail-closed missing allergens, fee+tax budget check, Base64/invisible/delimiter/role-spoof injections, forbidden override arguments, and same-turn `preview->place_order` block).
  - **Live Google Gemini evaluation**: explicitly **`NOT RUN`** (`GEMINI_API_KEY` not configured; zero fabricated metrics).
- [x] **Real defect found & fixed during Phase 9**: `CatalogRepository.list_restaurants(query=...)` previously matched only restaurant name/cuisine/description and missed dish names; updated to also match `Dish.name` via `EXISTS(...)`. Verified with new test in `test_commerce_api.py`.
- [x] Re-ran `ruff check app tests scripts ..\evaluations` (**All checks passed!**) and `18/18` regression tests (`test_evaluation_framework.py`, `test_commerce_api.py`, `test_prompt_injection.py`, `test_safety_checkpoints.py`, `test_mcp_remote_server.py`) in `133.44s`.
- [x] Reports generated in `evaluations/reports/eval_report_20261225_124731.{md,json}` and `evaluations/reports/latest.{md,json}`.

### Phase 10 — Deployment & Release (Packaging Complete — External Deployment & Keys Pending)
- [x] Implemented `React.lazy()` + `<Suspense>` route code splitting and Vite `manualChunks` (`react-vendor`, `data-vendor`, `supabase-vendor`, `ui-vendor`), reducing initial app entry chunk from `627.90 kB` (`182.95 kB` gzipped) to **`39.54 kB`** (`13.07 kB` gzipped) with **0 chunk-size warnings** and `6.29s` build time.
- [x] Hardened production deployment manifests: non-root `backend/Dockerfile` (`--proxy-headers`, `HEALTHCHECK`, `scripts/` included), multi-stage `frontend/Dockerfile` (`nginx:1.27-alpine` + `frontend/nginx.conf`), `frontend/vercel.json` (SPA fallback + security headers), `render.yaml` Blueprint, and secret-free `.env.example`.
- [x] Added HTTP security headers (`X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: strict-origin-when-cross-origin`) and `redact_secrets()` wrapping on `DomainError` JSON responses in `backend/app/main.py`.
- [x] Rewrote `README.md` and added `docs/DEPLOYMENT.md` with full setup, env vars, Supabase migration/seeding, MCP Inspector/client instructions, test commands, **exact honest Phase 9 metrics (including `#15`/`#29` dataset gaps & live Gemini `NOT RUN`)**, and remaining blockers.
- [x] Verified `npm run typecheck`, `npm run build` (`1768` modules, `6.29s`), `npm audit` (`0` vulnerabilities), frontend `src/` secret scan (`0` hits; vendor hit is `@supabase/supabase-js` prefix check `startsWith("sb_secret_")`), `ruff` (`0` errors), `17/17` security/health/confirmation/genie backend regressions, `SECURITY_HEADERS: OK`, and `validate_dataset.py` (`0` errors, 6 checksums).
- **Blocked / Not Yet Executed in This Environment (`NOT READY FOR PRODUCTION`)**:
  - Cloud deployment & live HTTPS URLs (`docker`, `gh`, `vercel`, `railway`, `flyctl` are not installed; `.git` has no remote).
  - Live Supabase Auth signup/login & Realtime push (`SUPABASE_URL`, `SUPABASE_ANON_KEY`, `SUPABASE_JWT_SECRET`, `VITE_SUPABASE_URL`, `VITE_SUPABASE_ANON_KEY` not set).
  - Live Google Gemini evaluation (`GEMINI_API_KEY` not set — explicitly **`NOT RUN`**).
  - Manual MCP Inspector test against deployed HTTPS `/mcp` and automated Playwright browser E2E against deployed frontend.

---

## Approved Design Decisions (Pre-Phase 1)

1. **Pricing Policy (Approved)**: Env-configurable `PricingConfig` defaulting to `DELIVERY_FEE_INR=0`, `PLATFORM_FEE_INR=0`, `TAX_RATE_PERCENT=0.0`, and `HIGH_VALUE_THRESHOLD_INR=2000`. `preview_order` always displays the complete payable breakdown.
2. **Primary LLM Provider (Approved)**: **Google Gemini** (`google-genai`) behind the provider-independent `LLMProvider` adapter interface.
3. **Database Strategy (Approved)**: **Supabase PostgreSQL** primary + local **PostgreSQL 16** (Docker Compose / local service) for development and automated testing. **No SQLite replacement.**
4. **Toolchain (Approved)**: Python **3.12+**. Docker Desktop preferred for reproducible environments, without blocking initial development when unavailable.
5. **High-Value (> ₹2,000) Human Approval (Approved Architecture)**: A second MCP tool call or elapsed timestamp is NOT proof of human consent. Requires trusted out-of-band human approval (`web_oob_ui` authenticated browser confirmation page via `high_value_approval_url` / non-MCP `POST /api/orders/high-value/approve`, or native MCP `elicitation/create` host UI when available). `place_order` independently validates the DB-recorded approval proof.
