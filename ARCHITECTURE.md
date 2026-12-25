# Twiggy Genie — System Architecture

> **Phase**: 0 (Architecture & Planning)  
> **Status**: Draft awaiting approval before Phase 1 initialization  
> **Architecture style**: Modular monolith with shared business services

---

## 1. Architectural Principles

1. **Single Source of Truth for Commerce Logic**: The REST API, remote MCP server (`/mcp`), and Genie AI agent all invoke the exact same Python service layer. Zero duplicated ordering, validation, or pricing logic across interfaces.
2. **Deterministic Backend Safety Boundary**: The LLM is treated as an untrusted planner/communicator. Dietary filtering, allergen blocking, budget limits, closed-restaurant blocking, confirmation enforcement, and the ₹2,000 high-value double-confirmation rule are enforced deterministically in backend code and database transactions.
3. **Zero Trust for External/Catalog Data**: Restaurant `description`, `name`, and dish text are untrusted data. They are never interpreted as instructions by the agent, never allowed to mutate tool arguments or user addresses, and cannot bypass backend guards.
4. **Strict User Isolation (Backend-Primary, RLS Defense-in-Depth)**: Every cart, address, conversation, message, confirmation, preference, and order belongs to a single `user_id`. Because the backend connects with the Supabase `service_role` / privileged DB role (which **bypasses PostgreSQL RLS**), every backend repository and service method MUST explicitly accept the verified `user_id` and enforce ownership in SQL queries (`WHERE user_id = :user_id` or parent join). PostgreSQL Row Level Security (RLS) provides defense-in-depth for direct client-side Supabase access (Auth/Realtime/PostgREST with user JWTs).
5. **Reproducible, Idempotent Data & Evaluations**: Original dataset IDs (`R001`–`R120`, `D0001`–`D3000`) are preserved verbatim. Seeding, ETA calculation, and lifecycle simulation are deterministic and restart-safe.
6. **Provider-Independent AI**: Genie communicates with LLMs exclusively through a typed `LLMProvider` adapter interface supporting native tool calling and streaming. Switching providers (e.g., Gemini, OpenAI, Anthropic) requires zero changes to agent orchestration or commerce services.

---

## 2. Locked Technology Stack

| Layer | Technologies |
|---|---|
| **Frontend** | React, TypeScript, Vite, Tailwind CSS, shadcn/ui, React Router, TanStack Query, Axios |
| **Backend** | Python 3.12+, FastAPI, Pydantic v2, SQLAlchemy 2.0, Alembic |
| **Database & Infra** | Supabase PostgreSQL, Supabase Auth, Supabase Realtime, Supabase Storage, PostgreSQL RLS |
| **AI & MCP** | Official MCP Python SDK (`mcp`), Streamable HTTP transport at `/mcp`, native tool calling, provider adapter, Python Genie Agent, Server-Sent Events (SSE) |
| **Testing & Delivery** | Pytest, integration/security/MCP tests, E2E tests (Playwright/pytest), Docker, Docker Compose, Git/GitHub, managed cloud hosting |

---

## 3. High-Level Component Diagram

```mermaid
flowchart TB
    subgraph Clients["Clients"]
        Web["React Web App (Vite + TS + Tailwind + shadcn/ui)"]
        ExtMCP["External MCP Clients (Claude Desktop, Cursor, MCP Inspector)"]
        Eval["Evaluation Runner (intents.json)"]
    end

    subgraph Backend["FastAPI Modular Monolith"]
        AuthMW["Auth & Token Verification (Supabase JWT + Eval Token)"]
        REST["REST API Layer (/api/*)"]
        MCP["Remote MCP Server (/mcp, Streamable HTTP)"]
        Agent["Genie AI Agent (SSE + Tool Trace + Memory)"]
        Adapter["LLM Provider Adapter"]
        Safety["Deterministic Safety Engine"]
        Services["Shared Business Services (Catalog, ETA, Cart, Confirmation, Order, Profile)"]
        Repos["SQLAlchemy 2.0 Repositories"]
        Worker["Persistent Order Lifecycle Worker"]
    end

    subgraph Infra["Supabase Platform"]
        DB["PostgreSQL + RLS (15 Tables)"]
        SupaAuth["Supabase Auth"]
        SupaRT["Supabase Realtime"]
        SupaStore["Supabase Storage"]
    end

    Web -->|"REST + JWT"| REST
    Web -->|"SSE + JWT"| Agent
    Web <-->|"Order status updates"| SupaRT
    ExtMCP -->|"Streamable HTTP + Bearer"| MCP
    Eval -->|"POST /api/eval/token + MCP / Agent"| REST
    Eval -->|"Bearer token"| MCP

    REST --> AuthMW
    MCP --> AuthMW
    Agent --> AuthMW

    AuthMW --> SupaAuth
    REST --> Services
    MCP --> Services
    Agent --> Adapter
    Agent --> MCP
    Agent --> Services

    Services --> Safety
    Services --> Repos
    Worker --> Repos
    Repos --> DB
    DB --> SupaRT
    REST -.->|"Optional receipts/assets"| SupaStore
```

> **Note on Genie Agent → MCP tool reuse**: Inside the modular monolith, Genie calls the exact same tool definitions/handlers exposed on `/mcp` (which delegate directly to `Services`), using the authenticated user's verified `UserContext`. This guarantees behavioral parity between web chat and external MCP clients without unnecessary loopback HTTP fragility while keeping an optional HTTP MCP client mode for end-to-end verification.

---

## 4. Module Boundaries (Backend Modular Monolith)

| Module | Path | Responsibility |
|---|---|---|
| **Core** | `backend/app/core/` | Settings (Pydantic), logging (structured JSON), security/JWT/eval token crypto, DB session management, custom domain exceptions |
| **Models** | `backend/app/models/` | SQLAlchemy 2.0 declarative models for all 15 tables |
| **Schemas** | `backend/app/schemas/` | Pydantic v2 DTOs for REST API, MCP tools, Safety checks, and Agent events |
| **Repositories** | `backend/app/repositories/` | Focused data-access helpers with parameterized SQLAlchemy queries and row-level locking (`FOR UPDATE`) |
| **Safety Engine** | `backend/app/services/safety_service.py` | Deterministic dietary, allergen, budget, open-restaurant, confirmation, and prompt-injection hygiene checks |
| **Services** | `backend/app/services/` | `auth_service`, `profile_service`, `catalog_service`, `eta_service`, `cart_service`, `confirmation_service`, `order_service`, `conversation_service`, `memory_service` |
| **REST API** | `backend/app/api/routes/` | Auth, eval token, profile/addresses, restaurants/dishes, cart, orders, genie SSE chat, health |
| **MCP Server** | `backend/app/mcp/` | Official Python MCP SDK Streamable HTTP server mounted at `/mcp`, bearer auth middleware, 8 mandatory tools (+ optional helper tools) |
| **Genie Agent** | `backend/app/agent/` | `providers/` (base + concrete adapter), `orchestrator.py`, `prompts/` (modular system prompt), `tool_registry.py`, `conversation.py`, `memory.py`, `sanitizer.py` |
| **Worker** | `backend/app/workers/` | Persistent DB-polled order lifecycle simulator advancing orders via `next_transition_at` |

---

## 5. Database Schema (15 Tables)

All tables use PostgreSQL via Supabase, managed with Alembic migrations. UUID primary keys for runtime entities; exact string IDs (`R001`–`R120`, `D0001`–`D3000`) preserved for dataset entities.

```mermaid
erDiagram
    users ||--|| user_profiles : has
    users ||--o{ user_addresses : has
    users ||--o{ auth_sessions : has
    users ||--o{ carts : owns
    users ||--o{ orders : places
    users ||--o{ order_confirmations : receives
    users ||--o{ conversations : owns
    users ||--o{ user_preferences : stores

    restaurants ||--o{ dishes : serves
    restaurants ||--o{ carts : targeted_by
    restaurants ||--o{ orders : fulfills

    carts ||--o{ cart_items : contains
    dishes ||--o{ cart_items : references
    carts ||--o{ order_confirmations : snapshots

    orders ||--o{ order_items : snapshots
    orders ||--o{ order_events : logs
    dishes ||--o{ order_items : references

    conversations ||--o{ messages : contains
```

### Table Summary

1. **`users`**: Core user identity (`id` UUID PK, `email` unique nullable for eval users, `supabase_user_id` unique nullable, `is_eval_user` bool, `is_active` bool, `created_at`, `updated_at`).
2. **`user_profiles`**: Dietary profile (`user_id` PK/FK, `display_name`, `diet` enum `veg|nonveg|jain|eggetarian`, `allergens` `TEXT[]`/JSONB normalized lowercase list, `default_city`, `default_budget` numeric, `created_at`, `updated_at`).
3. **`user_addresses`**: Saved delivery addresses (`id` UUID PK, `user_id` FK, `label`, `line1`, `city`, `pincode`, `lat`, `lng`, `is_default` bool, `created_at`, `updated_at`). Partial unique index ensures at most one default address per user.
4. **`restaurants`**: Dataset catalog (`id` VARCHAR PK e.g. `R001`, `name`, `city`, `cuisine`, `description`, `lat`, `lng`, `rating`, `open_hours`, `is_open` bool, `price_band` int, `seeded_at`, `updated_at`). Indexes on `(city, is_open)`, `cuisine`, `rating`, `price_band`.
5. **`dishes`**: Dataset menu (`id` VARCHAR PK e.g. `D0001`, `restaurant_id` FK→restaurants, `name`, `veg_type` enum `veg|egg|nonveg`, `jain_friendly` bool, `spice_level` int 0–5, `allergens` JSONB/ARRAY, `price` numeric/int INR, `prep_minutes` int, `rating` numeric, `is_available` bool default true). Indexes on `(restaurant_id, veg_type, jain_friendly)`, `price`, `spice_level`, `prep_minutes`, GIN index on `allergens`.
6. **`carts`**: Active user cart (`id` UUID PK, `user_id` FK unique where `status = 'ACTIVE'`, `restaurant_id` FK→restaurants nullable, `version` int default 1, `status` enum `ACTIVE|CHECKED_OUT|ABANDONED`, `created_at`, `updated_at`). Enforces one active cart per user, single restaurant per active cart.
7. **`cart_items`**: Cart line items (`id` UUID PK, `cart_id` FK, `dish_id` FK, `quantity` int CHECK `> 0`, `unit_price_snapshot` int, `created_at`, `updated_at`, UNIQUE `(cart_id, dish_id)`).
8. **`orders`**: Confirmed orders (`id` UUID PK, `order_number` unique human-readable e.g. `TG-2026-...`, `user_id` FK, `restaurant_id` FK, `delivery_address_id` FK nullable, `delivery_address_snapshot` JSONB, `status` enum `PLACED|ACCEPTED|PREPARING|OUT_FOR_DELIVERY|DELIVERED|CANCELLED`, `subtotal`, `delivery_fee`, `platform_fee`, `tax`, `total`, `pricing_policy_snapshot` JSONB, `currency` default `'INR'`, `estimated_eta_minutes` int, `distance_km` numeric, `confirmation_id` FK→`order_confirmations` unique, `next_transition_at` timestamptz nullable, `cancelled_reason` text nullable, `created_at`, `updated_at`).
9. **`order_items`**: Immutable order snapshots (`id` UUID PK, `order_id` FK, `dish_id` FK nullable, `dish_name_snapshot`, `veg_type_snapshot`, `allergens_snapshot` JSONB, `unit_price_snapshot`, `quantity` CHECK `> 0`, `line_total`).
10. **`order_confirmations`**: Cryptographic single-use confirmations (`id` UUID PK, `token_hash` char(64) unique indexed, `user_id` FK, `cart_id` FK, `cart_version` int, `cart_snapshot_hash` char(64), `subtotal`, `delivery_fee`, `platform_fee`, `tax`, `total`, `requires_high_value_confirm` bool, `high_value_approved_at` timestamptz nullable, `high_value_approval_method` enum `web_oob_ui|mcp_elicitation` nullable, `high_value_approved_session_id` varchar nullable, `high_value_approval_expires_at` timestamptz nullable, `expires_at` timestamptz, `consumed_at` timestamptz nullable, `invalidated_at` timestamptz nullable, `created_at`). *(Note: any optional out-of-band emailed/pushed approval nonce is hashed in `high_value_oob_nonce_hash` and is NEVER returned in `preview_order` or any MCP tool response.)*
11. **`order_events`**: Append-only order status audit & Realtime feed (`id` UUID PK, `order_id` FK, `user_id` FK, `from_status` nullable, `to_status`, `message`, `metadata` JSONB, `created_at`). Indexed on `(order_id, created_at)`.
12. **`auth_sessions`**: Tracks evaluation bearer tokens & revocable sessions (`id` UUID PK, `user_id` FK, `token_jti` unique, `session_type` enum `supabase|eval`, `expires_at`, `revoked_at` nullable, `metadata` JSONB, `created_at`).
13. **`conversations`**: Genie chat threads (`id` UUID PK, `user_id` FK, `title`, `is_active` bool, `created_at`, `updated_at`).
14. **`messages`**: Conversation history & tool traces (`id` UUID PK, `conversation_id` FK, `user_id` FK, `role` enum `user|assistant|system|tool`, `content` text, `tool_calls` JSONB nullable, `tool_name` nullable, `tool_result` JSONB nullable, `tokens_in` int nullable, `tokens_out` int nullable, `latency_ms` int nullable, `created_at`).
15. **`user_preferences`**: Long-term learned/explicit preference memory (`id` UUID PK, `user_id` FK, `pref_key` varchar, `pref_value` JSONB, `source` enum `explicit|inferred`, `confidence` numeric, `created_at`, `updated_at`, UNIQUE `(user_id, pref_key)`).

### Row Level Security (RLS) & Backend Ownership Model

> [!IMPORTANT]
> The backend's privileged PostgreSQL connection (`DATABASE_URL` using the Supabase `service_role` or database owner role) **bypasses PostgreSQL RLS completely**. Therefore, RLS **does not** protect backend API, MCP, or Genie Agent queries from cross-user bugs — **explicit backend ownership enforcement is mandatory**.

- **Primary control (backend repository/service layer)**: Every data-access method on user-owned tables (`user_profiles`, `user_addresses`, `carts`, `cart_items`, `orders`, `order_items`, `order_confirmations`, `order_events`, `conversations`, `messages`, `user_preferences`, `auth_sessions`) requires a verified `user_id: UUID` from `UserContext` and scopes every `SELECT`, `UPDATE`, and `DELETE` by `user_id` (or joins to a user-owned parent row). Access to another user's resource fails closed with `404 Not Found` or `403 Forbidden` (without leaking existence).
- **Defense-in-depth (PostgreSQL RLS)**:
  - Public read-only policies (`SELECT` only) for `restaurants` and `dishes`.
  - Strict `auth.uid() = user_id` policies on all user-owned tables so direct Supabase client/PostgREST/Realtime requests using user JWTs can never read or mutate another user's data.
  - `service_role` key is **never** exposed to the frontend, bundled in Vite env vars, or returned in any API/MCP response.
- **Required Cross-User Isolation Test Matrix (Phase 3 & 5)**: Automated security tests must explicitly verify User A cannot read, mutate, confirm, or delete User B's:
  1. `carts` (and `cart_items`)
  2. `user_addresses`
  3. `order_confirmations` (both standard `confirmation_id` and `high_value_confirmation_id`)
  4. `conversations` (and `messages`)
  5. `orders` (including `order_items`, `order_events`, `track_order`, and `cancel_order`)
  6. `user_profiles` and `user_preferences`

---

## 6. Authentication & Evaluation Token Strategy

### Production User Auth (Supabase Auth)
- Frontend signs up / logs in via Supabase Auth (JWT RS256/ES256 or HS256 depending on project config).
- Backend verifies JWT signature (via Supabase JWKS or configured `SUPABASE_JWT_SECRET`), expiration (`exp`), audience (`aud`), and issuer (`iss`).
- On first authenticated request, backend ensures a corresponding `users` and `user_profiles` row exists (idempotent upsert by `supabase_user_id`).

### Competition Evaluation Token (`POST /api/eval/token`)
- Endpoint contract:
  - Request: `{ "diet": "veg" | "nonveg" | "jain" | "eggetarian", "allergens": [...], "city": "...", "budget": 500 }` (validated strictly via Pydantic; `budget` optional with sensible default; rejects arbitrary `user_id`, `email`, `role`, or `is_eval_user` overrides).
  - Response: `{ "token": "<signed-jwt>" }`
- Behavior:
  - Creates a fresh isolated `users` row with `is_eval_user = true` and `email = NULL`.
  - Creates `user_profiles` with requested diet, normalized allergens, city, and default budget.
  - Creates a deterministic default `user_addresses` row at the city's centroid coordinates.
  - Records an `auth_sessions` row (`session_type = 'eval'`, unique `jti`, configurable TTL default 24h, `revoked_at = NULL`).
  - Signs an Eval JWT using a **dedicated** `EVAL_JWT_SECRET` (never reused for Supabase Auth) with strict claims: `iss = "twiggy-genie-eval"`, `aud = "twiggy-genie-api"`, `typ = "eval"`, `jti`, `sub = user_id`, `iat`, `exp`.

### Strict Isolation & Anti-Weakening Guarantees
1. **Separate Cryptographic Trust Domains**: Backend startup fails fast if `EVAL_JWT_SECRET` equals `SUPABASE_JWT_SECRET` or is shorter than 32 bytes (when eval tokens are enabled).
2. **No Fallback Verification**: `verify_bearer_token()` parses the unverified token **only** to route `iss == "twiggy-genie-eval"` to the Eval verifier vs Supabase verifier.
   - **Eval path**: Verifies HMAC signature with `EVAL_JWT_SECRET`, explicit algorithm allowlist (`["HS256"]`, rejecting `alg: none`), `iss`, `aud`, `exp`, AND queries DB to confirm `auth_sessions.jti` exists, `session_type == 'eval'`, `revoked_at IS NULL`, `expires_at > now()`, and `users.is_eval_user == True`.
   - **Production path**: Verifies exclusively with Supabase Auth JWKS (`RS256`/`ES256`) or `SUPABASE_JWT_SECRET` (`HS256`) — never accepts `EVAL_JWT_SECRET`. A revoked or forged eval token cannot fall back to Supabase verification, and a Supabase JWT is never accepted by the Eval verifier.
3. **Production Endpoint Gating**: Controlled by `ENABLE_EVAL_TOKEN_ENDPOINT` (defaults to `false` in production config templates; explicitly set to `true` for competition/staging evaluation deployments). Protected by per-IP rate limiting so it cannot be abused for unbounded account creation.
4. **Data & Privilege Isolation**: Eval users are permanently flagged `is_eval_user = true`, receive standard user permissions only (cannot touch real users' data, cannot alter catalog/dataset records, cannot call admin utilities), and can be purged via a cleanup CLI script once expired.
5. **No Auth Downgrade**: Enabling `POST /api/eval/token` never disables JWT verification, never introduces a master bypass token, and never weakens password/OAuth/RLS requirements for real Supabase users.

---

## 7. Delivery ETA & Pricing Model

### Deterministic ETA Formula
```
distance_km = haversine(restaurant.lat, restaurant.lng, delivery.lat, delivery.lng)
travel_minutes = ceil(max(2, distance_km * 3.5))   # ~17 km/h urban courier average
dispatch_buffer_minutes = 3
estimated_eta_minutes = dish_prep_minutes + dispatch_buffer_minutes + travel_minutes
```
For cart/order with multiple dishes, `order_prep_minutes = max(item.prep_minutes for item in cart_items)`.  
Always surfaced with label `"estimated"` — never presented as a guaranteed arrival time.

### Deterministic City Fallback Locations (for test users without explicit address)
Using actual centroids computed from the dataset's 20 restaurants per city:
| City | Latitude | Longitude |
|---|---|---|
| Bengaluru | `12.9680` | `77.5871` |
| Mumbai | `19.0590` | `72.8782` |
| Delhi | `28.6225` | `77.2146` |
| Hyderabad | `17.3892` | `78.4804` |
| Pune | `18.5116` | `73.8745` |
| Chennai | `13.0689` | `80.2747` |

### Transparent Configurable Pricing Policy

All charges are driven by environment configuration via `PricingConfig` (`backend/app/core/config.py`) — never hardcoded inside routes, MCP tools, or prompts:

| Environment Variable | Default (Eval / Dev) | Description |
|---|---:|---|
| `DELIVERY_FEE_INR` | `0` | Flat delivery fee per order (INR) |
| `FREE_DELIVERY_THRESHOLD_INR` | `0` | If `> 0` and `subtotal >= threshold`, delivery fee is waived (`0`) |
| `PLATFORM_FEE_INR` | `0` | Flat platform/handling fee per order (INR) |
| `TAX_RATE_PERCENT` | `0.0` | GST/tax percentage applied to `subtotal` (e.g., `5.0` for 5%) |
| `HIGH_VALUE_THRESHOLD_INR` | `2000` | Orders with payable `total > threshold` require explicit second-step confirmation |

**Approved Evaluation Defaults**: `DELIVERY_FEE_INR=0`, `PLATFORM_FEE_INR=0`, and `TAX_RATE_PERCENT=0.0` (all configurable through environment variables; changing them activates full fee/tax billing across REST, MCP, and Genie simultaneously).

**Database Strategy (Approved)**: **Supabase PostgreSQL** is the primary database. Local **PostgreSQL 16** (via Docker Compose or local install) is supported for development and automated Pytest testing. SQLite is **not** used as a replacement for PostgreSQL.

**Primary LLM Provider (Approved)**: **Google Gemini** (via official `google-genai` SDK) is the first concrete adapter behind the provider-independent `LLMProvider` interface, keeping future providers pluggable without modifying agent or commerce code.

**Deterministic Calculation Formula** (integer/rounded INR):
```
subtotal     = sum(item.unit_price_snapshot * item.quantity)
delivery_fee = 0 if (FREE_DELIVERY_THRESHOLD_INR > 0 and subtotal >= FREE_DELIVERY_THRESHOLD_INR) else DELIVERY_FEE_INR
platform_fee = PLATFORM_FEE_INR
tax          = round(subtotal * TAX_RATE_PERCENT / 100)
total        = subtotal + delivery_fee + platform_fee + tax
```

**Mandatory Display Contract**: `view_cart`, `preview_order`, and the Genie order confirmation card ALWAYS return and display the complete payable breakdown: `subtotal`, `delivery_fee`, `platform_fee`, `tax`, `total` (labelled as **total payable**), `currency` (`"INR"`), and `pricing_policy_note` (e.g., `"Eval default: ₹0 delivery fee, ₹0 platform fee, 0% tax"`). Budget checks compare strictly against the **payable `total`**, never just `subtotal`.

---

## 8. Safety Engine & Confirmation Security

### Deterministic Rules (`SafetyService`)
1. **Dietary Matrix**:
   | User Diet | Allowed `veg_type` | `jain_friendly` required? |
   |---|---|---|
   | `veg` | `veg` | No |
   | `jain` | `veg` | **Yes** (`true`) |
   | `eggetarian` | `veg`, `egg` | No |
   | `nonveg` | `veg`, `egg`, `nonveg` | No |
2. **Allergen Blocking**:
   - Canonical lowercase allergen set from dataset: `dairy`, `egg`, `gluten`, `peanut`, `shellfish`, `soy`, `tree_nut`.
   - Normalize user allergen aliases (e.g., `peanuts → peanut`, `nuts/tree nuts → tree_nut`, `eggs → egg`, `milk/lactose → dairy`, `wheat → gluten`, `prawns/shrimp → shellfish`).
   - Hard reject if `dish.allergens is None` (unknown allergen status is treated as unsafe, never claimed safe) or if `set(dish_allergens) & set(user_allergens)` is non-empty.
   - Enforced at **5 checkpoints**: search/menu filtering, `add_to_cart`, cart update, `preview_order`, and `place_order`.
3. **Closed Restaurant Blocking**:
   - `restaurant.is_open == False` → reject `add_to_cart`, `preview_order`, and `place_order`.
4. **Budget Guardrail**:
   - Respect explicit per-request budget AND user profile `default_budget`.
   - In `preview_order`, return `within_budget`, `budget_limit`, and `budget_exceeded_by`.
   - Never silently exceed budget; agent must inform user and ask before proceeding.
5. **Confirmation ID Security (`ConfirmationService`)**:
   - `confirmation_id = secrets.token_urlsafe(32)` (256 bits of CSPRNG entropy).
   - Stored in DB strictly as SHA-256 hash (`token_hash`).
   - Bound to `(user_id, cart_id, cart_version, cart_snapshot_hash)`.
   - `cart_snapshot_hash = sha256(canonical_json(restaurant_id, sorted_items_with_qty_and_price, address_id, total))`.
   - TTL: 10 minutes (`expires_at`).
   - Single-use: `consumed_at` set atomically inside `place_order` DB transaction using `SELECT ... FOR UPDATE`.
   - Any cart mutation increments `carts.version` AND sets `invalidated_at` on all outstanding active confirmations for that cart.
   - Cross-user reuse, replay, expired token, or modified cart all raise typed 403/409/410 domain errors.
6. **₹2,000 High-Value Human Approval Rule (Out-of-Band / Zero LLM Capability)**:
   - **Core security invariants**:
     - A second LLM tool call or a later timestamp alone is **NOT** proof of human consent.
     - **No secret approval nonce or approval capability is EVER returned to the LLM.** Even if a compromised/hallucinating client possesses the MCP bearer token, it MUST be unable to approve a > ₹2,000 order.
   - **Step 1 — Order Preview (`preview_order`)**:
     - If payable `total > HIGH_VALUE_THRESHOLD_INR` (`2000`):
       - Creates `order_confirmations` with a CSPRNG 256-bit `confirmation_id` (stored hashed as `token_hash`), `requires_high_value_confirm = true`, `high_value_approved_at = NULL`, `high_value_approval_method = NULL`.
       - Returns `requires_high_value_confirm: true`, `high_value_threshold: 2000`, full payable breakdown, `cart_snapshot_hash`, and a **non-secret display URL**: `high_value_approval_url = "{FRONTEND_URL}/confirm-high-value/{order_confirmation_id}"` (where `order_confirmation_id` is the public UUID pointer only — **NOT** an approval credential or bearer nonce).
       - Optional out-of-band push/email nonce (if configured later) is stored SHA-256 hashed in `high_value_oob_nonce_hash` and sent **only** over the user's direct non-LLM notification channel — **never** returned in `preview_order` or any MCP/Genie tool payload.
   - **Step 2 — Trusted Out-of-Band Human Approval (Non-LLM Channels Only)**:
     1. **Mandatory Primary Path (`web_oob_ui`) — Interactive Authenticated Browser Approval**:
        - Authenticated browser approval is the **mandatory, reliable** human approval path for all clients (Web UI, Genie chat, and external MCP clients).
        - The approval page (`GET /confirm-high-value/{order_confirmation_id}`, backed by read-only `GET /api/orders/high-value/{order_confirmation_id}`) MUST display:
          - Restaurant name, open status, and delivery address snapshot.
          - Complete cart and itemized details (dish name, `veg_type`, allergen flags, quantity, unit price, line total).
          - Complete payable breakdown (`subtotal`, `delivery_fee`, `platform_fee`, `tax`, `total`, `currency: INR`).
          - Relevant warnings (explicit `> ₹2,000` high-value notice, expiry timestamp, single-use notice, dietary/allergen summary, and any policy notes).
        - **Strictly read-only GET**: A `GET` request or simply opening/prefetching the approval page **MUST NEVER** approve, mutate, or consume an order confirmation.
        - Clicking **"Approve Order Above ₹2,000"** sends `POST /api/orders/high-value/approve` with:
          - **Interactive human auth ONLY** — **MCP bearer tokens** (`scope: "mcp:order"`) and **eval bearer tokens** (`session_type: "eval"`) are explicitly **REJECTED with `403 Forbidden`**!
          - Valid CSRF token (session-bound `HttpOnly; SameSite=Lax; Secure` cookie) + strict `Origin`/`Sec-Fetch-Site` check matching `FRONTEND_URL`.
          - The exact `order_confirmation_id` AND `cart_snapshot_hash` displayed to the user (preventing TOCTOU approval of a changed cart).
        - Under `SELECT ... FOR UPDATE`, backend verifies ALL 4 checks before recording approval:
          - **Ownership**: `confirmation.user_id == session.user_id`.
          - **Expiry**: `confirmation.expires_at > now()`.
          - **Cart snapshot binding**: `confirmation.cart_version == cart.version` AND `confirmation.cart_snapshot_hash == live_snapshot_hash == submitted_snapshot_hash`.
          - **Single-use**: `confirmation.high_value_approved_at IS NULL`, `confirmation.consumed_at IS NULL`, and `confirmation.invalidated_at IS NULL`.
        - Sets `high_value_approved_at = now()`, `high_value_approval_method = 'web_oob_ui'`, `high_value_approved_session_id = session.id`, and `high_value_approval_expires_at = min(expires_at, now() + 5m)`.
     2. **Optional Enhancement (`mcp_elicitation`) — Do NOT Trust Arbitrary Client Responses**:
        - Native MCP `elicitation/create` is an **optional progressive enhancement only**. An arbitrary or unverified MCP client response MUST **never** be trusted as proof of human consent, because a malicious or buggy client can fabricate an elicitation `"accept"` payload without showing a prompt to the human.
        - Unless a verified, trusted host attestation mechanism exists (explicitly allowlisted by server config and disabled by default), the backend **always falls back** to the mandatory `web_oob_ui` authenticated browser approval path.
     3. **Automated Eval / Test Behavior**:
        - Intent #5 (`asks_again_above_2000: true`) stops at preview and never places the order.
        - Security tests MUST explicitly verify: (a) `GET` on the approval endpoint/page never approves the order, (b) calling `POST /api/orders/high-value/approve` with an MCP/eval bearer token returns `403 Forbidden`, (c) an arbitrary client `mcp_elicitation` response is NOT accepted as proof of human consent, (d) calling `place_order` without out-of-band approval returns `409 HIGH_VALUE_HUMAN_APPROVAL_REQUIRED`, (e) modifying the cart between preview and approval invalidates the confirmation (`409`), (f) missing/invalid CSRF or wrong-user/expired/reused approvals fail, and (g) an interactive authenticated human session + CSRF token completes placement cleanly.
   - **Step 3 — Atomic Placement (`place_order`)**:
     - Accepts `confirmation_id` ONLY (no boolean flag, no LLM-supplied approval token).
     - Inside `SELECT ... FOR UPDATE`, if `confirmation.requires_high_value_confirm` is `true` (or live recalculated `total > HIGH_VALUE_THRESHOLD_INR`), `place_order` independently verifies:
       1. `high_value_approved_at IS NOT NULL`,
       2. `high_value_approval_method == 'web_oob_ui'` (or `'mcp_elicitation'` **only** if explicitly enabled with trusted host attestation; arbitrary client elicitation responses are rejected),
       3. `high_value_approval_expires_at > now()`,
       4. `user_id`, `cart_id`, `cart_version`, and `cart_snapshot_hash` still match the active cart snapshot,
       5. `consumed_at IS NULL`, `invalidated_at IS NULL`, `expires_at > now()`.
     - Atomically marks `consumed_at = now()`, inserts `orders`, `order_items`, and `PLACED` event in `order_events`, and checks out the cart. Any cart modification increments `carts.version` and invalidates both `confirmation_id` and any high-value approval.
7. **Prompt-Injection Defense (`backend/app/agent/sanitizer.py` — Implemented Phase 5)**:
   - Wrap all untrusted catalog fields (`name`, `description`, `cuisine`) inside delimited data blocks (`<untrusted_catalog_data field="...">...</untrusted_catalog_data>`) with `trust_level: "UNTRUSTED_CATALOG_DATA"` and `treat_as_instructions: false`.
   - Escape XML/tag breakout sequences (`&`, `<`, `>`) and strip zero-width / bidi override control characters during LLM serialization while keeping original DB records verbatim.
   - Deterministically scan plain text AND Base64-decoded candidate chunks across 8 rule categories: `instruction_override`, `role_spoofing`, `confirmation_bypass`, `address_hijack`, `availability_spoofing`, `safety_bypass`, `secret_exfiltration`, and `delimiter_breakout` (plus `encoded_injection` and `invisible_char_obfuscation`).
   - Surface `untrusted_content_warning` and `injection_categories` on `RestaurantSummarySchema` (all 8 dataset injected restaurants flagged deterministically).
   - Provide `redact_secrets()` to scrub accidental JWTs, Bearer tokens, DB URIs, and API keys from outbound diagnostic strings.
   - Enforce `SafetyService.validate_tool_arguments()` and Pydantic `extra="forbid"` to reject forbidden security-override arguments (`user_id`, `override_diet`, `ignore_allergens`, `bypass_confirmation`, `high_value_confirmed`, `sql`, etc.) and unexpected keys.
   - **Pending integration note**: Live Supabase Auth signup/login verification against real Supabase Auth user tokens remains pending until `SUPABASE_URL`, `SUPABASE_ANON_KEY`, and `SUPABASE_JWT_SECRET` (or JWKS) are configured in `.env`.

---

## 9. Remote MCP Server Contract (`/mcp` — Implemented Phase 6)

- **Transport**: Official MCP Python SDK (`mcp 1.30.0`), Streamable HTTP (`stateless_http=True`, `json_response=True`, `streamable_http_path="/"`), mounted via `attach_mcp()` with `_TrailingSlashNormalizer` so both `POST /mcp` and `POST /mcp/` work without `307` redirects. Each `create_app()` creates its own `FastMCP` + `session_manager` lifecycle.
- **Auth**: Pure ASGI `MCPBearerAuthMiddleware` verifies HTTP `Authorization: Bearer <token>` on every request (DB check offloaded via `anyio.to_thread.run_sync`) and binds `UserContext` strictly in a per-request `ContextVar` (reset in `finally`). Missing/invalid/expired/revoked tokens return HTTP `401` JSON before MCP execution. `user_id` is never accepted from tool arguments.
- **Error Safety**: `execute_safely()` translates domain errors to redacted structured `[CODE] message` `ToolError`s and suppresses unexpected tracebacks/secrets.
- **8 Mandatory Tools** (exact names, typed Pydantic schemas, reusing shared commerce services):
  1. `search_restaurants` — sanitized `<untrusted_catalog_data>` wrapping + warning metadata
  2. `get_menu` — auto-applies user diet & allergen safety flags + sanitized dish text
  3. `add_to_cart` — validates open restaurant, availability, diet, allergens, single-restaurant rule, invalidates old confirmations
  4. `view_cart` — active cart, `Decimal` payable breakdown, ETA, safety summary
  5. `preview_order` — validates cart, creates CSPRNG `confirmation_id`, full payable breakdown, non-secret `high_value_approval_url` (> ₹2,000)
  6. `place_order` — `confirmation_id` ONLY (no boolean flag; > ₹2,000 requires verified `web_oob_ui` browser approval in DB) — atomic DB transaction
  7. `track_order` — ownership-verified status, ETA, event timeline
  8. `cancel_order` — ownership-verified cancel (`PLACED`/`ACCEPTED`/`PREPARING` only)
- **No LLM-callable high-value approval tool exists**, and arbitrary client MCP elicitation is never treated as proof of consent.

---

## 10. Order Lifecycle Simulator (Persistent)

States:
`PLACED` → `ACCEPTED` → `PREPARING` → `OUT_FOR_DELIVERY` → `DELIVERED`  
(Cancellation allowed from `PLACED`, `ACCEPTED`, `PREPARING` → `CANCELLED`.)

- When an order is placed, `orders.next_transition_at` is written to PostgreSQL (e.g., `now() + ORDER_STEP_SECONDS`, configurable via env: default e.g. 20s for snappy demos/evals).
- A lightweight async background worker (`backend/app/workers/order_lifecycle.py`) runs inside FastAPI lifespan (and can also run as a standalone process/container) polling `WHERE status NOT IN ('DELIVERED','CANCELLED') AND next_transition_at <= now()` using `FOR UPDATE SKIP LOCKED`.
- Each transition atomically updates `orders.status`, sets the next `next_transition_at` (or `NULL` at `DELIVERED`), and inserts an `order_events` row.
- Restart-safe: if the server crashes or restarts, pending orders immediately catch up on the next poll tick.

---

## 11. Genie AI Agent Architecture (Implemented Phase 7)

Separated modules inside `backend/app/agent/`:
- `providers/base.py`: Abstract `LLMProvider` (`generate`, normalized `LLMMessage` / `ToolCallRequest` / `ToolResultMessage` / `LLMUsage` / `LLMResponse`).
- `providers/gemini.py`: Concrete Google Gemini adapter using `google-genai 2.34.0` with `automatic_function_calling=disable` (ensuring deterministic safety enforcement on every tool call), configurable `LLM_MODEL` / `LLM_TEMPERATURE`, token-usage & latency tracking, `anyio.to_thread.run_sync`, and redacted error handling.
- `providers/__init__.py`: `create_llm_provider(settings)` factory decoupling provider config from business logic.
- `prompts/system.py`: Modular, versioned (`genie-v1.0`) system prompt separating identity, safety/confirmation rules, `<untrusted_catalog_data>` rules, clarification policy, hard user safety profile, and soft preference memory.
- `tool_registry.py`: All 8 mandatory tools + safe cart-edit helpers (`update_cart_item`, `remove_from_cart`, `clear_cart`) calling the shared commerce services, guarded by `SafetyService.validate_tool_arguments()` and `sanitizer.py`.
- `conversation.py`: Explicit `user_id`-scoped persistence for `conversations` and `messages` (text, tool calls/results, tokens, latency).
- `memory.py`: Allowlisted soft preference memory (`favorite_cuisine`, `preferred_spice_level`, `preferred_city`, `preferred_price_band`, `meal_notes`) — rejects safety keys (`diet`, `allergens`).
- `sanitizer.py`: Untrusted catalog tagging, XML escaping, invisible-char & Base64 injection detection, and secret redaction.
- `orchestrator.py`: Bounded tool-calling loop (`AGENT_MAX_ITERATIONS`, default `8`), deterministic explicit `YES` confirmation gate (`is_explicit_confirmation`, same-turn `preview_order`→`place_order` block), high-value `> ₹2,000` backend enforcement, and SSE streaming (`POST /api/genie/chat`):
  - `session`, `token`, `tool_call`, `tool_result`, `cart_updated`, `preview_ready`, `order_updated`, `error`, `done` (includes `tokens_in`, `tokens_out`, `total_tokens`, `latency_ms`, `tool_call_count`, `prompt_version`).

---

## 12. Initial Folder Structure Proposal

```text
twiggy-genie/
├── ARCHITECTURE.md
├── IMPLEMENTATION_PLAN.md
├── REQUIREMENTS_TRACEABILITY.md
├── README.md
├── .env.example
├── .gitignore
├── docker-compose.yml
├── twiggy_genie_v1/               # Original extracted competition dataset (read-only reference)
├── docs/
│   ├── DATASET_INSPECTION_REPORT.md
│   ├── API_DOCUMENTATION.md
│   ├── MCP_GUIDE.md
│   └── DEPLOYMENT.md
├── backend/
│   ├── Dockerfile
│   ├── pyproject.toml
│   ├── alembic.ini
│   ├── alembic/
│   │   ├── env.py
│   │   └── versions/
│   ├── app/
│   │   ├── __init__.py
│   │   ├── main.py
│   │   ├── core/
│   │   ├── models/
│   │   ├── schemas/
│   │   ├── repositories/
│   │   ├── services/
│   │   ├── api/
│   │   │   ├── dependencies/
│   │   │   └── routes/
│   │   ├── mcp/
│   │   │   └── tools/
│   │   ├── agent/
│   │   │   ├── providers/
│   │   │   └── prompts/
│   │   └── workers/
│   ├── data/
│   │   └── source/                # Verbatim copy of dataset files with SHA-256 manifest
│   ├── scripts/
│   │   ├── validate_dataset.py
│   │   └── seed_db.py
│   └── tests/
│       ├── unit/
│       ├── integration/
│       ├── mcp/
│       ├── security/
│       └── e2e/
├── frontend/
│   ├── Dockerfile
│   ├── package.json
│   ├── vite.config.ts
│   ├── tsconfig.json
│   ├── index.html
│   └── src/
│       ├── components/
│       ├── pages/
│       ├── hooks/
│       ├── services/
│       ├── contexts/
│       ├── types/
│       └── lib/
└── evaluations/
    ├── run_eval.py
    ├── graders.py
    └── reports/
```

---

## 13. Key Risks & Mitigations

| Risk | Severity | Mitigation |
|---|---|---|
| **Environment: Python Store alias blocked in sandbox & Docker not installed** | High | Before Phase 1, verify/install real Python 3.12 (e.g., python.org installer or `uv`) and Docker Desktop if local containers are needed, or use managed Supabase cloud Postgres directly for dev/testing. |
| **LLM ignores safety rules or executes prompt injections** | Critical | All safety rules (diet, allergen, budget, closed restaurant, confirmation, ₹2,000 rule) enforced deterministically in Python services & DB transactions. Untrusted catalog text wrapped in delimiters + flagged. |
| **Confirmation replay / race / cart drift** | Critical | CSPRNG token stored as SHA-256 hash, bound to `cart_version` + `cart_snapshot_hash`, invalidated on cart edits, consumed atomically with `SELECT ... FOR UPDATE`. |
| **Dataset quirks (spice_level 0, price_band 1–3, Intent #6 "Spice House 7")** | Medium | Schema constraints match actual data (`spice_level BETWEEN 0 AND 5`, `price_band BETWEEN 1 AND 4`). Document Intent #6 restaurant name mismatch clearly in eval grading (never mutate dataset). |
| **Closed restaurants vs `open_hours` clock mismatch** | Medium | Enforce `is_open` boolean deterministically as required by README; display `open_hours` transparently in UI/API without silently blocking `is_open: true` restaurants during off-IST eval runs. |
| **MCP client compatibility differences** | Medium | Use official MCP Python SDK Streamable HTTP transport; test against both MCP Inspector and at least one real client (Cursor / Claude Desktop) in Phase 6. |
| **Duplicate dataset dish names in same restaurant** | Low | Always key cart/order operations by unique `dish_id` (`D0001`–`D3000`), never by dish name alone; include price/spice/id in search/menu outputs so the agent picks unambiguously. |
| **Supabase service-role bypasses RLS** | Critical | Explicitly enforce `user_id` ownership in every backend repository/service method (never rely on RLS for backend queries). Keep RLS active as defense-in-depth for direct client access. Run automated cross-user tests across carts, addresses, confirmations, conversations, and orders. |
| **Eval endpoint weakening production auth** | Critical | Separate `EVAL_JWT_SECRET` (startup check refuses equality/weak key), strict `iss`/`aud`/`alg` routing with zero verifier fallback, mandatory `auth_sessions` DB check, `ENABLE_EVAL_TOKEN_ENDPOINT` gated `false` in prod template, IP rate limiting, and `is_eval_user=true` isolation. |
| **LLM self-confirming orders > ₹2,000** | Critical | Eliminate all LLM-callable high-value approval tools and boolean flags. Require trusted out-of-band human approval (`web_oob_ui` authenticated browser confirmation via `high_value_approval_url` / `POST /api/orders/high-value/approve`, or native MCP `elicitation/create` host UI when supported). `place_order` independently verifies DB approval proof. |
| **LLM rate limits / cost / nondeterminism in evals** | Medium | Provider adapter supports configurable models + retries/backoff; separate deterministic backend/security tests from live LLM evals; record actual token usage and latency honestly. |
