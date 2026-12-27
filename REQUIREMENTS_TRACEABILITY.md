# Twiggy Genie — Requirements Traceability Matrix

> Statuses reflect **actual executed evidence** (`PASS` = verified with evidence, `PARTIAL` = verified locally or with known gaps, `NOT TESTED` = requires live external credentials/manual client).

---

## Mandatory Competition Requirements (M1–M6)

| ID | Requirement / Sub-Requirement | Concrete Implementation | Verification Evidence | Status |
|---|---|---|---|---|
| **M1.1** | User signup, login, logout & Supabase JWT verification | `backend/app/core/security.py`, `backend/app/services/auth_service.py`, `frontend/src/contexts/AuthContext.tsx` | `test_security_tokens.py` (`6/6`), `test_auth_and_profile.py` (`4/4`), live Render `401` negative checks, `REAL_USERS: 1` provisioned in prod; *live user logout revocation stateless for Supabase JWTs* | **PARTIAL** *(live login works per user; full logout replay test pending)* |
| **M1.2** | Profile management & diets (`veg`, `nonveg`, `jain`, `eggetarian`), allergens, default budget, multiple addresses | `backend/app/services/profile_service.py`, `frontend/src/pages/ProfilePage.tsx` | `test_auth_and_profile.py::test_profile_crud_all_four_diets_and_addresses_single_default` *(address edit UI not wired in `ProfilePage`)* | **PASS (Backend)** / **PARTIAL (UI)** |
| **M1.3** | Exact `POST /api/eval/token` contract & strict auth isolation | `backend/app/api/routes/eval.py`, `backend/app/core/security.py` | `test_auth_and_profile.py` (`3/3`), `test_security_tokens.py`; live Render returns `403 EVAL_ENDPOINT_DISABLED` (prod-safe default) | **PASS** |
| **M1.4** | Cross-user isolation (explicit `user_id` scoping + RLS defense-in-depth) | `0002_enable_rls_policies.py`, all repositories in `backend/app/repositories/` | `test_user_isolation.py`, `test_mcp_remote_server.py`, `test_genie_api.py`, `evaluations/adversarial.py` | **PASS** |
| **M2.1** | Restaurant discovery & filters (city, cuisine, veg, price band, rating, ETA, open status, dish keywords) | `catalog_repository.py`, `catalog_service.py`, `restaurants.py` | `test_commerce_api.py` + **verified live on Render** (`120` restaurants, `6` cities, `9` closed, `Delhi+chicken=13`) | **PASS** |
| **M2.2** | Menu retrieval & dish filters (diet, `jain_friendly`, spice `0–5`, allergens, price, dish detail) | `catalog_service.py`, `restaurants.py` | `test_commerce_api.py` + **verified live on Render** (`R001/menu`, `R013/menu`, `D0001`) | **PASS** |
| **M2.3** | Deterministic delivery ETA (`prep_minutes + buffer + travel_time`) & city fallback coords | `backend/app/services/eta_service.py` | `test_eta_and_safety.py::test_haversine_and_eta_deterministic` | **PASS** |
| **M2.4** | Cart management (CRUD, single-restaurant rule, configurable Decimal pricing) | `cart_service.py`, `cart.py`, `config.py` (`PricingConfig`) | `test_commerce_api.py`, `test_eta_and_safety.py` | **PASS** |
| **M2.5** | Closed restaurants never accept orders (`is_open == false`) | `safety_service.py`, `cart_service.py`, `order_service.py` | `test_commerce_api.py::test_all_nine_closed_restaurants_rejected`, Phase 9 MCP `9/9` | **PASS** |
| **M2.6** | Order lifecycle (`PLACED→DELIVERED`), cancel, history & persistent DB simulator | `order_service.py`, `order_lifecycle.py` | `test_commerce_api.py::test_order_lifecycle_tracking_history_and_cancellation` (**PASS** on isolated local PG 17) | **PASS** |
| **M3.1** | Remote authenticated MCP server at `/mcp` (official Python MCP SDK, Streamable HTTP) | `backend/app/mcp/server.py`, `backend/app/mcp/auth.py` | `test_mcp_remote_server.py` (`3/3` via real Python MCP client); live Render `/mcp` returns `401` for missing/invalid Bearer | **PARTIAL** *(manual MCP Inspector test against live HTTPS `/mcp` pending)* |
| **M3.2** | All 8 exact mandatory MCP tools & typed schemas | `backend/app/mcp/schemas.py`, `backend/app/mcp/tools/{catalog,cart,orders}.py` | `test_mcp_remote_server.py::test_mcp_real_client_all_eight_tools_security_and_isolation` | **PASS (Local live TCP)** |
| **M3.3** | Cryptographic confirmation security (CSPRNG, SHA-256, TTL, single-use `FOR UPDATE`, snapshot binding) | `confirmation_service.py`, `order_service.py` | `test_confirmations_and_high_value.py::test_confirmation_replay_expiry_cross_user_and_cart_change` | **PASS** |
| **M3.4** | Out-of-band human approval for orders `> ₹2,000` (browser-only, `SameSite=None; Secure; HttpOnly`, CSRF, `Origin`, `no-store`, `403` for eval/MCP) | `orders.py`, `confirmation_service.py`, `ConfirmHighValuePage.tsx` | `test_confirmations_and_high_value.py` (`3/3`, incl. HTTPS cross-origin `SameSite=none; Secure; HttpOnly` test in Wave 1) | **PASS (Local HTTPS)** *(live browser test pending)* |
| **M4.1** | Provider-independent LLM adapter (`LLMProvider` + Google Gemini `google-genai`) | `providers/base.py`, `providers/gemini.py`, `conversation.py` | `test_genie_agent.py` (`7/7`, incl. Wave 1 parallel tool-call grouping & turn-boundary truncation); *live Gemini API not tested* | **PARTIAL** *(live Gemini `NOT TESTED`)* |
| **M4.2** | Genie NL ordering, multi-turn edits, clarification, preview & explicit `YES` confirmation | `orchestrator.py`, `prompts/system.py`, `tool_registry.py` | `test_genie_api.py` (`2/2`), deterministic 40-intent suite (`38/40`) | **PARTIAL** *(live Gemini `NOT TESTED`)* |
| **M5.1** | Deterministic diet (`veg`, `jain`, `eggetarian`, `nonveg`) & fail-closed allergen checks at all 5 checkpoints | `safety_service.py` | `test_eta_and_safety.py`, `test_safety_checkpoints.py` (`4/4`), Phase 9 MCP suite (`7/7` allergens, Jain, Eggetarian) | **PASS** |
| **M5.2** | Budget guardrails against payable `total` | `safety_service.py`, `confirmation_service.py` | `test_safety_checkpoints.py::test_budget_enforcement_includes_configured_fees_and_tax` | **PASS** |
| **M5.3** | Prompt-injection defense (XML delimiters, detector, Base64/invisible/breakout, forbidden args) | `sanitizer.py`, `safety_service.py`, `catalog_service.py` | `test_prompt_injection.py` (`4/4`), Phase 9 `8/8` live MCP injected restaurants, Render returns `8` flagged | **PASS** |
| **M6.1** | Automated evaluation runner (`intents.json` ≥ 25, target 40) with honest metrics | `evaluations/{run_eval,graders,deterministic,adversarial,pricing}.py` | `test_evaluation_framework.py` (`3/3`), `run_eval.py --mode both`: deterministic `38/40` (`0` violations), adversarial/MCP `12/12`, live Gemini `NOT RUN` | **PARTIAL** *(live Gemini `NOT RUN`)* |

---

## Goal / Bonus Targets (G1–G3)

| ID | Target | Implementation | Evidence | Status |
|---|---|---|---|---|
| **G1** | Streaming responses & readable tool-call trace | `routes/genie.py` (SSE), `GenieChatPage.tsx` | `test_genie_api.py` (`2/2`), frontend build `PASS` | **PASS (Backend)** / **PARTIAL (Live UI untested)** |
| **G2** | Preference memory | `agent/memory.py`, `user_preferences` table | `test_genie_api.py` (blocks `allergens`/`diet` override keys) | **PASS** |
| **G3** | Live order tracking | `order_events`, `OrderTrackingPage.tsx` (Realtime + 5s poll) | Backend lifecycle `PASS`; `supabase_realtime` publication not yet enabled in Alembic (polling fallback works) | **PARTIAL** |
