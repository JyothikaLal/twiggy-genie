# REST API & MCP Tool Reference

Twiggy Genie's HTTP API and MCP endpoint use the same authenticated commerce services and database. All amounts are INR; all orders are simulated.

- Development base URL: `http://127.0.0.1:8000`
- Hosted base URL: `https://twiggy-genie-qbtm.onrender.com`
- Swagger UI: `/docs`; OpenAPI specification: `/openapi.json`
- MCP endpoint: `/mcp` (stateless Streamable HTTP)

## Authentication and profiles

| Method | Route | Access |
|---|---|---|
| GET | `/health` | Public process health |
| GET | `/api/health` | Public database/catalogue health |
| POST | `/api/auth/signup` | Public |
| POST | `/api/auth/login` | Public |
| POST | `/api/auth/logout` | Bearer |
| GET | `/api/profile` | Bearer |
| PATCH | `/api/profile` | Bearer |
| POST | `/api/eval/token` | Public synthetic evaluation account |

Signup accepts email, password, city, address, diet, allergens, budget, and optional paired latitude/longitude. Login returns a scoped bearer credential. The evaluator endpoint creates an isolated fresh user and empty cart and returns exactly `{"token":"..."}`; evaluation users cannot log in with passwords.

Set a token in the current shell for protected requests (do not print it or save it to source control):

```bash
BASE=http://127.0.0.1:8000
TOKEN=$(curl -fsS "$BASE/api/eval/token" \
  -H 'Content-Type: application/json' \
  -d '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}' \
  | python -c 'import json,sys; print(json.load(sys.stdin)["token"])')
curl -fsS "$BASE/api/profile" -H "Authorization: Bearer $TOKEN"
```

API bearer tokens expire after `AUTH_TOKEN_TTL_SECONDS` (default 24 hours) and are individually revoked on logout. Passwords use Argon2 hashing; token digests use SHA-256. Protected routes resolve the user server-side; never send another user's ID as part of a tool request.

Diet values are `veg`, `jain`, `eggetarian`, `nonveg`. City/address changes without an explicit coordinate pair use a city-centre approximation. If changing city without a new address, the old address is replaced with a city-centre label. Profile edits increment the profile version when data changes, invalidating older checkout authorization. The profile editor is not exposed to the LLM as a tool.

## Catalogue and cart

| Method | Route | Purpose |
|---|---|---|
| GET | `/api/restaurants` | Discover restaurants with query parameters |
| POST | `/api/restaurants/search` | Discover restaurants with JSON filters |
| GET | `/api/restaurants/{restaurant_id}/menu` | Menu with eligibility indicators |
| GET | `/api/cart` | Current validated draft |
| POST | `/api/cart/items` | Add, set, remove, replace, restrict or clear draft |
| DELETE | `/api/cart` | Start a fresh draft |
| POST | `/api/cart/preview` | Read-only validated draft, no checkout token |

Search accepts `query`, `restaurant_name`, `dish_query`, `restaurant_id`, `cuisine`, `diet`, `veg_type`, `exclude_allergens`, `max_price`, `max_total`, `quantity`, `min_rating`, `min_spice_level`, `max_spice_level`, `max_eta_minutes`, `sort_by`, `limit`, `offset`, and `dishes_per_restaurant`. Restaurant discovery is limited to open restaurants in the user's city with eligible matching dishes. Menu requests support `eligible_only=true`. Raw restaurant descriptions are withheld.

```bash
curl -fsS "$BASE/api/restaurants/search" \
  -H "Authorization: Bearer $TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{"diet":"veg","exclude_allergens":["peanut"],"max_total":300,"max_eta_minutes":30,"min_spice_level":4}'
```

`max_price` is a per-dish limit; `max_total` includes quantity. Price and ETA are calculated from authoritative stored data. Cart constraints must be persisted in the draft, not merely supplied to discovery.

Example JSON bodies for `POST /api/cart/items` (substitute eligible dish IDs from the actual results):

| Operation | Body |
|---|---|
| Add | `{"dish_id":"D2114","quantity":1,"operation":"add","constraints":{"max_total":300,"max_eta_minutes":30,"exclude_allergens":["peanut"]}}` |
| Set absolute quantity | `{"dish_id":"D2114","quantity":2,"operation":"set"}` |
| Replace | `{"dish_id":"D2101","replace_dish_id":"D2114","operation":"replace"}` |
| Remove | `{"dish_id":"D2101","operation":"remove"}` |
| Tighten constraints | `{"operation":"restrict","constraints":{"exclude_allergens":["dairy"]}}` |
| Clear | `{"operation":"clear"}` |

A cart may only contain items from one restaurant. Draft restrictions can become tighter; saved user diet and allergens always apply. A clear operation starts a new draft; conversational clients must retain applicable diet and allergy restrictions. A mutation that would violate the complete draft is rejected, except repair operations that remove/reduce items or tighten restrictions where supported. Explicit total caps cannot be waived by spending approval. ETA is an approximation, and catalogue opening flags are static.

## Checkout and order lifecycle

| Method | Route | Purpose |
|---|---|---|
| POST | `/api/orders/preview` | Validate and issue spending review or final confirmation |
| POST | `/api/orders` | Place an explicitly confirmed simulated order (201) |
| GET | `/api/orders` | Owned order history |
| GET | `/api/orders/{order_id}` | Track owned order |
| POST | `/api/orders/{order_id}/cancel` | Cancel before preparation |

All require a bearer token. Request formal preview with an empty JSON object:

```bash
curl -fsS "$BASE/api/orders/preview" \
  -H "Authorization: Bearer $TOKEN" \
  -H 'Content-Type: application/json' -d '{}'
```

A valid cart within the saved budget and at or below ₹2,000 produces `CONFIRMATION_REQUIRED` with the priced draft, delivery information, `confirmation_id` and `expires_at`. Otherwise a valid but higher-spend cart produces `ADDITIONAL_APPROVAL_REQUIRED` with `review_id`, review reasons and expiry; no final confirmation has been issued.

Only after an actual human approves the spending warning, pass this body to the preview endpoint using the exact returned ID:

```json
{"review_id":"<server-issued review ID>","acknowledge_review":true}
```

Show the new final priced preview to the human. After a **separate final approval**, POST the exact final confirmation to `/api/orders`:

```json
{"confirmation_id":"<server-issued confirmation ID>"}
```

Never submit a review ID to place an order, fabricate an approval, log IDs or use a model-generated yes. Both token types expire after 300 seconds by default. Version, owner, purpose, fingerprint, expiry and consumption checks guard against reuse or stale state. Placement snapshots prices/items and clears the cart atomically. Orders are simulated; statuses progress through PLACED, ACCEPTED, PREPARING, OUT_FOR_DELIVERY and DELIVERED. Cancellation is permitted before preparation and is terminal.

## Chat API

| Method | Route | Response |
|---|---|---|
| POST | `/api/chat/sessions` | Create a conversation |
| GET | `/api/chat/sessions` | Up to 50 owned sessions |
| GET | `/api/chat/sessions/{session_id}` | Up to 100 recent messages plus safe pending summary |
| POST | `/api/chat/sessions/{session_id}/messages` | JSON turn result |
| POST | `/api/chat/sessions/{session_id}/stream` | SSE turn result |

All require authentication. Message input is a single `message` string (maximum 1,600 characters). Do not send extra user IDs, assistant messages or approval flags.

```bash
SID=$(curl -fsS -X POST "$BASE/api/chat/sessions" \
  -H "Authorization: Bearer $TOKEN" \
  | python -c 'import json,sys; print(json.load(sys.stdin)["session_id"])')
curl -fsSN "$BASE/api/chat/sessions/$SID/stream" \
  -H "Authorization: Bearer $TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{"message":"order something spicy under 300 that arrives in 30 minutes, no peanuts, I am vegetarian"}'
```

The same orchestrator handles JSON and SSE. Review any returned preview; send a separate actual user message such as `{"message":"yes"}` only after viewing the relevant spending warning or final preview. A different chat cannot consume this chat's pending approval, and commerce checks still apply across sessions.

### Streaming events

| Event | Meaning |
|---|---|
| `meta` | Turn metadata |
| `tool_call`, `tool_result` | Redacted tool invocation and observed result |
| `cart`, `preview`, `order` | Authoritative draft, safe preview or simulated order |
| `notice` | Informational message, provider fallback or blocked operation |
| `delta` | Chunk of verified assistant text |
| `done` | Final result including text, status, cart, preview, order, pending and metrics |
| `error` | Interrupted stream; inspect persisted cart/order state before retrying |

The wire format is named SSE events with JSON data containing a `type` field. Chat previews do not disclose raw review/confirmation IDs. Statuses include CLARIFICATION_REQUIRED, SUGGESTIONS, NO_MATCH, BLOCKED, CONFIRMATION_REQUIRED, ADDITIONAL_APPROVAL_REQUIRED, ORDER_PLACED, ORDER_TRACKED, ORDER_CANCELLED, CART_UPDATED, CART_VIEW, DECLINED and ERROR.

Metrics include mode (`rules`, `groq`, `groq_fallback`), model, tool/model calls, prompt/completion tokens, provider failure, latency and estimated model cost. Cost is null when unavailable, not assumed zero.

## MCP Streamable HTTP

The official MCP SDK implements the stateless HTTP transport with JSON responses (not an SSE-only endpoint). Every request, including initialization and tool discovery, must include a valid `Authorization: Bearer TOKEN` header. External clients must support fixed bearer credentials or custom headers; OAuth-only clients are not supported.

### Typed tools

| Tool | Example arguments | Result |
|---|---|---|
| `search_restaurants` | `{"diet":"veg","max_total":300,"max_eta_minutes":30,"min_spice_level":4}` | Eligible restaurant/dish matches |
| `get_menu` | `{"restaurant_id":"R085","eligible_only":true}` | Menu and eligibility data |
| `add_to_cart` | `{"dish_id":"D2114","quantity":1,"constraints":{"max_total":300,"max_eta_minutes":30}}` | Validated draft; supports cart edit operations above |
| `view_cart` | `{}` | Owned draft and exact totals |
| `preview_order` | `{}` | Expiring final confirmation or spending review |
| `place_order` | `{"confirmation_id":"<issued ID>"}` | Simulated order after human approval |
| `track_order` | `{"order_id":"<issued ID>"}` | Owned order status |
| `cancel_order` | `{"order_id":"<issued ID>"}` | Cancelled order (before preparation only) |

Tool input/output schemas are generated from Pydantic models. Results include structuredContent and compatible JSON TextContent. Business errors use `isError=true` and a JSON error object such as `{"error":{"code":"...","message":"..."}}`. Invalid bearer authentication returns HTTP 401. The server does not accept client-specified principal IDs or arbitrary prices.

Carry discovery constraints into cart mutation/restriction arguments. Follow the formal preview and spending approval contract above when using MCP; a fixed bearer credential cannot verify that an acknowledgement came from a human.

### Client verification

With the backend running, obtain a synthetic token using the authentication example above. For the hosted endpoint, set BASE to the hosted HTTPS origin before obtaining the token.

```bash
python -m scripts.mcp_smoke --base-url "$BASE"
npx -y @modelcontextprotocol/inspector --cli "$BASE/mcp" \
  --transport http --method tools/list --header "Authorization: Bearer $TOKEN"
unset TOKEN
```

For interactive verification, run `npx -y @modelcontextprotocol/inspector`, open the local URL it prints, select Streamable HTTP, specify the MCP URL and Authorization header, and keep proxy authentication enabled. Do not expose Inspector publicly. The optional smoke argument `--place-test-order` explicitly approves a simulated order for a fresh test user. The client also checks typed discovery, allergen exclusion and invalid confirmation rejection.

For public hosting, use HTTPS and configure `MCP_ALLOWED_HOSTS` (hostname only) and if necessary `MCP_ALLOWED_ORIGINS` (scheme and hostname/port). Render's external hostname and local loopback hosts are accepted automatically. Do not disable host/origin safeguards. Direct cross-origin browser MCP would require a deliberate CORS policy, which is not included.

See [architecture](../ARCHITECTURE.md) for trust boundaries and [deployment](../deploy/README.md) for cloud configuration.
