# Twiggy Genie — Production Deployment & Verification Guide

## Live Deployment URLs

- **Frontend (Vercel)**: https://twiggy-genie-xi-two.vercel.app
- **Backend & `/mcp` (Render Free Docker)**: https://twiggy-genie-api-zvky.onrender.com
- **GitHub Repository**: https://github.com/Appana-Leela/twiggy-genie

---

## 1. Architecture in Production

```text
Browser (React SPA on Vercel HTTPS)
  ├── REST & SSE (/api/*)  ──▶ FastAPI + Genie Agent (Render Docker HTTPS, plan: free)
  ├── Auth & Realtime      ──▶ Supabase Cloud (Auth ES256/JWKS, PostgreSQL 17, RLS)
  └── Remote MCP Clients   ──▶ Streamable HTTP (/mcp) on Render HTTPS
```

- **Backend & MCP**: `render.yaml` (`plan: free`, `backend/Dockerfile` non-root user, `--proxy-headers --forwarded-allow-ips='*'`, `HEALTHCHECK` on `/api/health`).
- **Frontend**: `frontend/vercel.json` (SPA rewrites + `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `Permissions-Policy`; lazy-loaded route splitting `41.89 kB` entry chunk).
- **Database**: Supabase PostgreSQL (`postgresql+psycopg://...?sslmode=require`), RLS enabled on all 15 tables, explicit `user_id` ownership in every backend repository.

---

## 2. Environment Variable Notes

### Render (Backend Only — Never Expose Secrets)
- `DATABASE_URL` — Supabase PostgreSQL URL with `?sslmode=require`.
- `SUPABASE_URL` — Required; auto-derives JWKS URL (`{SUPABASE_URL}/auth/v1/.well-known/jwks.json`) and issuer for `ES256`/`RS256` user tokens.
- `SUPABASE_JWT_SECRET` — **Leave blank** on new Supabase projects using `ES256`/`RS256` signing keys (only needed for legacy `HS256`).
- `GEMINI_API_KEY` — Google Gemini API key (backend-only).
- `FRONTEND_URL` — `https://twiggy-genie-xi-two.vercel.app` (no trailing slash).
- `CORS_ORIGINS` — `https://twiggy-genie-xi-two.vercel.app` (exact origin; never `*` with credentials).
- `ENABLE_EVAL_TOKEN_ENDPOINT` — Keep `false` in production (returns `403`). Set `true` only during controlled competition evaluation windows with a strong `EVAL_JWT_SECRET` (`>= 32` chars).
- Pricing defaults: `DELIVERY_FEE_INR=0`, `PLATFORM_FEE_INR=0`, `TAX_RATE_PERCENT=0`, `HIGH_VALUE_THRESHOLD_INR=2000`.

### Vercel (Frontend — Public Only)
- `VITE_API_BASE_URL=https://twiggy-genie-api-zvky.onrender.com`
- `VITE_SUPABASE_URL=https://<project>.supabase.co`
- `VITE_SUPABASE_ANON_KEY=<sb_publishable_... key>` (`@supabase/supabase-js` `2.121.0` supports `sb_publishable_...` natively).
- **Never** add `GEMINI_API_KEY`, `DATABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY`, or JWT secrets to Vercel.

### Supabase Dashboard
- **Authentication → URL Configuration**: set **Site URL** to `https://twiggy-genie-xi-two.vercel.app` and add `https://twiggy-genie-xi-two.vercel.app/**` to **Redirect URLs**.
- **Optional Realtime Push**: enable `supabase_realtime` publication for `public.order_events` in Database → Replication (5s polling fallback already keeps tracking live without it).

---

## 3. Free-Tier Operational Notes

- **Render cold start**: Free Docker web services sleep after 15 minutes idle and take **~35–37s** to wake up. Frontend Axios timeout is `60s` with automatic transient retry and a `"Waking up server…"` indicator (valid Supabase sessions are never cleared on timeout/`5xx`).
- **Cross-origin high-value CSRF**: In `APP_ENV=production`, `tg_hv_csrf` uses `SameSite=None; Secure; HttpOnly` + `X-CSRF-Token` + `Origin` validation + `Cache-Control: no-store`.
- **Lifecycle worker**: Persistent DB timestamps (`next_transition_at`) survive restarts; overdue order transitions catch up once the container wakes up.

---

## 4. Manual Post-Deploy Verification Checklist

- [x] `GET https://twiggy-genie-api-zvky.onrender.com/api/health` → `200 OK` (`phase: "release-0.1.0"`)
- [x] `GET https://twiggy-genie-api-zvky.onrender.com/api/health/ready` → `200 OK` (`database: "connected"`)
- [x] Catalog live: `120` restaurants, `6` cities, `9` closed, `8` flagged injections, dish-keyword search working
- [x] CORS exact origin (`https://twiggy-genie-xi-two.vercel.app`), `credentials: true`, `X-CSRF-Token` exposed
- [x] All private routes & `/mcp` return `401` without/with invalid Bearer tokens; `/api/eval/token` returns `403`
- [x] Vercel SPA routes (`/`, `/restaurants`, `/login`, `/genie`) serve `200 OK` with HSTS & security headers; zero secret literals in built JS
- [ ] **Manual**: Test complete browser journey on Vercel (Signup/Login → Profile → Menu → Cart → Genie AI → Preview → YES → Order → Track → Cancel)
- [ ] **Manual**: Test `> ₹2,000` high-value browser approval end-to-end on Vercel → Render
- [ ] **Manual**: Verify `GEMINI_API_KEY` on Render + run `evaluations/run_eval.py --mode gemini` with a real key
- [ ] **Manual**: Connect **MCP Inspector** (`npx @modelcontextprotocol/inspector`) to `https://twiggy-genie-api-zvky.onrender.com/mcp` with a valid Bearer token and test all 8 tools
