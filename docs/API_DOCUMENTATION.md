# Twiggy Genie — API & Remote MCP Documentation

> **Current Phase**: Phase 6 (REST API + Remote MCP Server `/mcp`)  
> **Note**: Genie AI Agent (`/api/genie/chat`) is scheduled for Phase 7. Live Supabase Auth UI signup/login is pending Supabase Auth credentials in `.env`.

---

## 1. Authentication

All protected REST endpoints and the remote MCP endpoint (`/mcp`) require:
```http
Authorization: Bearer <token>
```

Two strictly isolated token domains are supported:
1. **Production Supabase Auth JWT** (`RS256`/`ES256` via JWKS or `HS256` via `SUPABASE_JWT_SECRET`).
2. **Competition Evaluation Token** (`HS256` signed with separate `EVAL_JWT_SECRET`, verified against `auth_sessions`).

### Obtain an Evaluation Token (`POST /api/eval/token`)
*(Enabled only when `ENABLE_EVAL_TOKEN_ENDPOINT=true`.)*

```json
// Request
{
  "diet": "veg",
  "allergens": ["peanut"],
  "city": "Bengaluru",
  "budget": 500
}

// Response (200 OK)
{
  "token": "<bearer-jwt>"
}
```

Rejects unknown fields (`extra="forbid"`) including `user_id`, `role`, or `is_eval_user`.

---

## 2. REST API Endpoints

| Group | Method & Path | Auth | Purpose |
|---|---|---|---|
| **Health** | `GET /api/health` | Public | Liveness check (`200 OK`) |
| | `GET /api/health/ready` | Public | PostgreSQL readiness check (`200` / `503`) |
| **Auth** | `GET /api/auth/me` | Bearer | Current user identity & dietary profile |
| | `POST /api/auth/logout` | Bearer | Revokes eval session immediately |
| **Eval** | `POST /api/eval/token` | Rate-limited | Creates isolated eval user, profile, city centroid address & bearer token |
| **Profile** | `GET /api/profile` | Bearer | Read diet, allergens, city, default budget |
| | `PUT /api/profile` | Bearer | Update diet (`veg`/`nonveg`/`jain`/`eggetarian`), allergens, city, budget |
| | `GET /api/addresses` | Bearer | List user-owned delivery addresses |
| | `POST /api/addresses` | Bearer | Create address (first address defaults automatically) |
| | `GET /api/addresses/{id}` | Bearer | Read address (owner-scoped) |
| | `PUT /api/addresses/{id}` | Bearer | Update address / switch default atomically |
| | `DELETE /api/addresses/{id}` | Bearer | Delete address (promotes remaining default) |
| **Catalog** | `GET /api/restaurants` | Optional Bearer | Search/filter restaurants (`query`, `city`, `cuisine`, `veg_only`, `max_price_band`, `min_rating`, `max_eta_minutes`, `open_only`) |
| | `GET /api/restaurants/{id}` | Optional Bearer | Restaurant detail with ETA & `untrusted_content_warning` |
| | `GET /api/restaurants/{id}/menu` | Optional Bearer | Menu with filters & auto profile diet/allergen filtering |
| | `GET /api/dishes/{id}` | Optional Bearer | Dish detail with safety evaluation |
| **Cart** | `GET /api/cart` | Bearer | Active cart, live `Decimal` pricing breakdown, ETA, validation status |
| | `POST /api/cart/items` | Bearer | Add `{dish_id, quantity}` (enforces open restaurant, safety, single restaurant; invalidates confirmations) |
| | `PUT /api/cart/items/{dish_id}` | Bearer | Update `{quantity}` (`0` removes; invalidates confirmations) |
| | `DELETE /api/cart/items/{dish_id}` | Bearer | Remove item (invalidates confirmations) |
| | `DELETE /api/cart` | Bearer | Clear cart (invalidates confirmations) |
| **Orders** | `POST /api/orders/preview` | Bearer | Revalidate cart, calculate breakdown & ETA, generate single-use `confirmation_id` |
| | `GET /api/orders/high-value/{id}` | Interactive Only | Read-only high-value approval view + sets CSRF cookie/header (**never approves**) |
| | `POST /api/orders/high-value/approve` | Interactive + CSRF + Origin | Trusted out-of-band human approval for orders > ₹2,000 (**rejects eval/MCP tokens with 403**) |
| | `POST /api/orders` | Bearer | Atomic placement using `{confirmation_id}` only (no boolean override) |
| | `GET /api/orders` | Bearer | User order history |
| | `GET /api/orders/{id}` | Bearer | Order detail + snapshots + events |
| | `GET /api/orders/{id}/track` | Bearer | Live status, ETA & event timeline |
| | `POST /api/orders/{id}/cancel` | Bearer | Cancel while `PLACED`, `ACCEPTED`, or `PREPARING` |

---

## 3. Remote MCP Server (`/mcp`)

- **Transport**: Official MCP Python SDK (`mcp 1.30.0`), Streamable HTTP (`stateless_http=True`, `json_response=True`).
- **Endpoint**: `<BASE_URL>/mcp` (supports both `/mcp` and `/mcp/` directly without `307` redirects).
- **Authentication**: `Authorization: Bearer <token>` on every request. Missing/invalid/expired/revoked tokens return HTTP `401` JSON before MCP execution.
- **Identity Isolation**: `user_id` is stored strictly in a per-request `ContextVar` derived from the verified Bearer token — never read from tool arguments.

### Mandatory Tools (Exact Names)

| Tool | Inputs | Key Guarantees |
|---|---|---|
| `search_restaurants` | `query`, `city`, `cuisine`, `veg_only`, `max_price_band`, `min_rating`, `max_eta_minutes`, `open_only` | Returns `untrusted_content_warning` + `<untrusted_catalog_data>` wrapping |
| `get_menu` | `restaurant_id`, `query`, `veg_type`, `jain_only`, `min_spice`, `max_spice`, `max_price`, `exclude_allergens`, `apply_profile_safety` | Auto-applies user diet/allergen profile; untrusted dish names wrapped |
| `add_to_cart` | `dish_id`, `quantity` (1–50) | Enforces open restaurant, availability, diet, allergen, single restaurant; invalidates confirmations |
| `view_cart` | *(none)* | Full payable breakdown in INR (`subtotal`, `delivery_fee`, `platform_fee`, `tax`, `total`), ETA & safety check |
| `preview_order` | `address_id`, `budget_limit` | Issues expiring single-use `confirmation_id`; > ₹2,000 returns non-secret `high_value_approval_url` |
| `place_order` | `confirmation_id` *(only)* | Atomic placement; verifies ownership, expiry, single-use, snapshot hash & out-of-band browser approval > ₹2,000 |
| `track_order` | `order_id` | Owner-scoped order status, ETA & event timeline |
| `cancel_order` | `order_id`, `reason` | Owner-scoped cancel (`PLACED`/`ACCEPTED`/`PREPARING` only) |

### Connecting External MCP Clients

#### MCP Inspector
```powershell
npx @modelcontextprotocol/inspector
```
- Transport: **Streamable HTTP**
- URL: `http://127.0.0.1:8000/mcp` (or deployed HTTPS `/mcp`)
- Header: `Authorization: Bearer <your-token>`

#### Cursor (`mcp.json`)
```json
{
  "mcpServers": {
    "twiggy-genie": {
      "url": "https://<your-deployed-host>/mcp",
      "headers": {
        "Authorization": "Bearer <your-token>"
      }
    }
  }
}
```

#### Claude Desktop (via `mcp-remote`)
```json
{
  "mcpServers": {
    "twiggy-genie": {
      "command": "npx",
      "args": [
        "-y",
        "mcp-remote",
        "https://<your-deployed-host>/mcp",
        "--header",
        "Authorization: Bearer ${TWIGGY_TOKEN}"
      ],
      "env": {
        "TWIGGY_TOKEN": "<your-token>"
      }
    }
  }
}
```

> **Note**: Phase 6 verified `/mcp` end-to-end using the official Python MCP SDK client (`streamablehttp_client` + `ClientSession`) against a live Uvicorn TCP server. Manual testing with MCP Inspector / Cursor / Claude Desktop will be performed against the deployed HTTPS endpoint in Phase 10 (or locally once you start the server).
