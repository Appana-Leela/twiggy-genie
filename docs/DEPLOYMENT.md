# Twiggy Genie — Production Deployment & Verification Guide

> **Release Readiness Note**: This guide documents the exact reproducible deployment steps using the prepared Dockerfiles, `frontend/nginx.conf`, `frontend/vercel.json`, and `render.yaml`. No cloud deployment URLs are claimed until deployed and verified live over HTTPS.

---

## 1. Architecture in Production

```
Browser (React SPA on Vercel / Nginx HTTPS)
  ├── REST & SSE (/api/*)  ──▶ FastAPI + Genie Agent (Render Docker HTTPS)
  ├── Auth & Realtime      ──▶ Supabase Cloud (Auth, PostgreSQL 17, RLS, Realtime)
  └── Remote MCP Clients   ──▶ Streamable HTTP (/mcp) on FastAPI HTTPS
```

- **Backend & MCP**: `backend/Dockerfile` (non-root user, `--proxy-headers --forwarded-allow-ips='*'`, `HEALTHCHECK` on `/api/health`).
- **Frontend**: `frontend/vercel.json` (recommended managed host) or multi-stage `frontend/Dockerfile` (`nginx:1.27-alpine` + `frontend/nginx.conf`).
- **Database**: Supabase PostgreSQL (`postgresql+psycopg://...?sslmode=require`), RLS enabled on all 15 tables, explicit `user_id` ownership in every backend repository.

---

## 2. Backend & `/mcp` Deployment (Render Blueprint)

1. Push the repository to a **public GitHub repo** (verify `.env` is NOT staged or committed).
2. In Render, create a new **Blueprint** pointing at `render.yaml`.
3. Configure these **secret** environment variables in Render (never commit them):
   - `DATABASE_URL` — Supabase PostgreSQL connection string with `?sslmode=require`
   - `SUPABASE_URL`, `SUPABASE_ANON_KEY`, `SUPABASE_JWT_SECRET` (or `SUPABASE_JWKS_URL`)
   - `EVAL_JWT_SECRET` — distinct random value (`>= 32` chars; never equal to `SUPABASE_JWT_SECRET`)
   - `GEMINI_API_KEY` — Google Gemini API key
   - `FRONTEND_URL` — exact HTTPS URL of the deployed frontend (e.g., `https://twiggy-genie.vercel.app`)
   - `CORS_ORIGINS` — comma-separated allowed origins (exact HTTPS frontend origin; no `*` with credentials)
4. Keep `ENABLE_EVAL_TOKEN_ENDPOINT=false` in production unless running a controlled competition evaluation window with a strong `EVAL_JWT_SECRET` and rate limiting.
5. Keep initial evaluation pricing defaults unless changing policy intentionally:
   `DELIVERY_FEE_INR=0`, `PLATFORM_FEE_INR=0`, `TAX_RATE_PERCENT=0`, `HIGH_VALUE_THRESHOLD_INR=2000`.
6. Confirm health check:
   - `GET https://<api-host>/api/health` → `200 OK`
   - `GET https://<api-host>/api/health/ready` → `200 OK` (`database: "connected"`)
7. Confirm SSE streaming is NOT buffered (`Cache-Control: no-cache`, `X-Accel-Buffering: no` are already set on `POST /api/genie/chat`).

### Database Migration & Idempotent Seeding (Run Once Against Production DB)

```bash
cd backend
alembic upgrade head
python scripts/validate_dataset.py
python scripts/seed_db.py
```

Verify counts: `120` restaurants (`R001`–`R120`), `3,000` dishes (`D0001`–`D3000`).

---

## 3. Frontend Deployment (Vercel)

1. Import the GitHub repository in Vercel and set **Root Directory** to `frontend`.
2. Framework preset: **Vite** (`npm run build`, output `dist`).
3. Configure **only public** environment variables:
   - `VITE_API_BASE_URL=https://<api-host>`
   - `VITE_SUPABASE_URL=https://<project>.supabase.co`
   - `VITE_SUPABASE_ANON_KEY=<supabase-anon-key>`
   - **NEVER** add `GEMINI_API_KEY`, `DATABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY`, or JWT secrets to Vercel.
4. `frontend/vercel.json` automatically configures SPA rewrites and security headers (`X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `Permissions-Policy`).
5. Add your deployed frontend URL to **Supabase Auth → URL Configuration → Site URL & Redirect URLs**.

---

## 4. External Remote MCP Verification (MCP Inspector)

After deploying HTTPS:

1. Obtain an evaluation bearer token (only when `ENABLE_EVAL_TOKEN_ENDPOINT=true`) or a Supabase Auth user JWT:
   ```bash
   curl -sS -X POST "https://<api-host>/api/eval/token" \
     -H "Content-Type: application/json" \
     -d '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}'
   ```
2. Launch MCP Inspector locally:
   ```bash
   npx @modelcontextprotocol/inspector
   ```
3. Configure:
   - **Transport**: `Streamable HTTP`
   - **URL**: `https://<api-host>/mcp`
   - **Header**: `Authorization: Bearer <TOKEN>`
4. Verify all **8 mandatory tools** appear with input/output schemas:
   `search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`, `track_order`, `cancel_order`.
5. Verify negative auth cases:
   - Missing header → `401 MISSING_TOKEN`
   - Invalid token → `401 INVALID_TOKEN`
   - Revoked token (after `POST /api/auth/logout`) → `401 TOKEN_REVOKED`
6. Verify confirmation & high-value gates:
   - Calling `place_order` without `preview_order` fails.
   - Modifying cart after `preview_order` invalidates the confirmation ID.
   - Carts `> ₹2,000` return `requires_high_value_confirm: true` and block `place_order` until approved via the authenticated browser page.

### Cursor / Claude Desktop Config Example

See [API_DOCUMENTATION.md](./API_DOCUMENTATION.md) for JSON client snippets using `https://<api-host>/mcp` and `Authorization: Bearer <TOKEN>`.

---

## 5. Pre-Release Sign-Off Checklist

- [ ] `DATABASE_URL` configured on host over SSL/TLS (`?sslmode=require`)
- [ ] `SUPABASE_URL`, `SUPABASE_ANON_KEY`, `SUPABASE_JWT_SECRET`, `VITE_SUPABASE_URL`, `VITE_SUPABASE_ANON_KEY` configured
- [ ] `GEMINI_API_KEY` configured on backend only & live `evaluations/run_eval.py --mode gemini` executed with real metrics
- [ ] Live signup/login, profile edit, restaurant→cart→preview→YES confirm→order→track verified in deployed browser
- [ ] High-value (`> ₹2,000`) authenticated browser approval verified (and eval token rejected `403`)
- [ ] Remote HTTPS `/mcp` tested via MCP Inspector (valid, invalid, expired/revoked tokens + all 8 tools)
- [ ] GitHub repository public with `.env` excluded and verified secret-free
