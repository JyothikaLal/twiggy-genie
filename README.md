# Twiggy Genie — Phases 0–9 (public demo)

Twiggy Genie is an authenticated food-ordering application, remote MCP server and React chat workspace backed by PostgreSQL. The supplied catalogue and evaluation intents are preserved. Phase 8 evaluation is measured; Phase 9 public deployment and its actual evaluation results are documented below.

## Start locally (Linux, from the project root)

Prerequisites: Python 3.12, Node.js 20.19+ (or a compatible newer LTS), Docker and Docker Compose. A fresh dedicated PostgreSQL database can be substituted for Docker by changing DATABASE_URL in .env.

```bash
cp .env.example .env
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements.txt
docker compose up -d --wait
python -m app.dataset
python -m unittest tests.test_dataset -v
```

Apply the committed migration to your dedicated database. Do not regenerate the initial migration.

```bash
alembic upgrade head
alembic check
python -m app.seed_data
python -m app.seed_data
pytest -q
```

On subsequent setup runs the repository should already contain that committed migration: run `alembic upgrade head` rather than creating another initial revision.

```bash
uvicorn app.main:app --reload --port 8000
```

From a second terminal in the project root:

```bash
curl http://127.0.0.1:8000/api/health
cd frontend
npm install
npm run build
npm run dev
```

Expect 120 restaurants, 3000 dishes, and 111 open restaurants. Vite is normally at http://localhost:5173. Backend docs: http://127.0.0.1:8000/docs.

## Implementation status

Authentication, user profiles, catalogue discovery, carts, order lifecycle, secure checkout, authenticated MCP, Genie agent and responsive React UI are implemented through Phase 7. Formal natural-language evaluations are implemented and measured. Public deployment verification and its measured results are documented below.

Keep .env and tokens out of Git. The database credentials in compose.yaml are for a localhost development container only. Verify competition permission to put the supplied raw dataset in a public repository before pushing.

## Phase 2 — Authentication and profiles

Use the same database and initial migration; no new migration is needed. Tokens
are opaque bearer credentials stored only as SHA-256 digests, expire in 24 hours
by default (AUTH_TOKEN_TTL_SECONDS), and are revoked individually at logout.
Passwords are Argon2 hashes. Do not share tokens or .env.

| Method | Endpoint | Auth |
|---|---|---|
| POST | /api/auth/signup | Public |
| POST | /api/auth/login | Public |
| POST | /api/auth/logout | Bearer |
| GET | /api/profile | Bearer |
| PATCH | /api/profile | Bearer |
| POST | /api/eval/token | Public (required by evaluator) |

Example evaluator profile:
`{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}`.

Every successful evaluator-token request creates a fresh user and empty cart,
and returns exactly `{"token":"..."}`. Pass this token in the
`Authorization: Bearer TOKEN` header. This is the same identity resolver that
the forthcoming MCP server will use.

Signup requires an email, password and delivery address, plus city. Diet,
allergens and budget have safe defaults. Coordinates are optional as a pair;
if absent, the catalogue's city-centre approximation is used. Changing the city
or address without coordinates resets the approximation. If the city changes
without an address, the old address is replaced with a city-centre label.

Profile edits increment profile_version when data actually changes. Commerce
must revalidate the pending cart and bind checkout confirmations to this version.
The REST profile route is not an AI-callable profile modification tool.
Public evaluation accounts cannot log in with a password. The required public
evaluation endpoint is appropriate for the competition simulator; rate limits
and an abuse policy are still needed for a real production service.

Verify locally after applying Phase 2:
```bash
alembic check
python -m unittest tests.test_auth_schemas -v
pytest -q
```
Run integration tests against the dedicated local development database only.

## Phase 3 — Commerce API

All commerce routes need the bearer token from signup/login or /api/eval/token.
Catalogue and cart handlers are shared services that will be reused by MCP/Genie.

| Method | Endpoint | Purpose |
|---|---|---|
| GET | /api/restaurants | Filtered restaurant discovery (query params) |
| POST | /api/restaurants/search | Same discovery with JSON filters |
| GET | /api/restaurants/{restaurant_id}/menu | Menu with explicit eligibility indicators |
| GET | /api/cart | Current validated draft |
| POST | /api/cart/items | Add, set, remove, replace, restrict or clear the cart |
| DELETE | /api/cart | Start a fresh draft |
| POST | /api/cart/preview | Validate and preview the complete draft (read-only, no checkout token) |
| GET | /api/orders | User-owned order history |
| GET | /api/orders/{order_id} | Track order |
| POST | /api/orders/{order_id}/cancel | Cancel before preparation |

Search supports query (restaurant/cuisine/dish), restaurant_name, dish_query,
restaurant_id, cuisine, diet, veg_type, exclude_allergens, max_price,
max_total (price multiplied by quantity), quantity, min_rating (restaurant),
min_spice_level, max_spice_level, max_eta_minutes, sort_by, limit, offset,
and dishes_per_restaurant. Search returns only open same-city restaurants
with eligible dishes. Every dish condition is checked on the same dish.
Menus return all matching menu entries with eligibility flags by default;
eligible_only=true hides ineligible dishes. Raw restaurant descriptions are
never exposed. The dataset's static is_open flag is authoritative; open_hours
is descriptive metadata, not a live opening-hours scheduler.

All prices are rupees and fetched from the catalogue. There are no invented
fees. ETA = prep_minutes + ceil(Haversine km * ROAD_DISTANCE_FACTOR /
TRAVEL_SPEED_KMH * 60). The cart ETA uses the maximum dish preparation
time plus the shared travel time (one restaurant per draft). The ETA is an
approximation, not a guaranteed real-world delivery time.

Cart examples:

```json
{"dish_id":"D2114","quantity":1,"operation":"add","constraints":{"max_total":300,"max_eta_minutes":30,"exclude_allergens":["peanut"]}}
```
```json
{"dish_id":"D2114","quantity":2,"operation":"set"}
```
```json
{"dish_id":"D2101","replace_dish_id":"D2114","operation":"replace"}
```
```json
{"dish_id":"D2101","operation":"remove"}
```

Use restrict to persist newly stated constraints even when the current draft
must be repaired: {"operation":"restrict","constraints":{"exclude_allergens":["dairy"]}}.
Diet, allergy exclusions, explicit total budget and ETA in draft constraints
can only become stricter, never looser. A separate clear operation starts a
fresh draft (saved profile restrictions always remain in force). An agent
must preserve current conversational safety restrictions when starting a new
draft. Every mutation is checked against the complete proposed cart before
persistence; removing/reducing items and tightening restrictions remain possible
to repair a draft after a profile change. A saved profile budget is a review
threshold; an explicit max_total is a hard cap. Cart output flags both above-
budget and above-Rs. 2000 acknowledgement requirements. No draft is an order.

Orders use immutable dish/price/dietary snapshots. The time-driven status
simulator advances through PLACED, ACCEPTED, PREPARING, OUT_FOR_DELIVERY,
DELIVERED. ORDER_SIM_SECONDS_PER_MINUTE defaults to one real second per
simulated minute, with a 20-second minimum total simulation duration. Cancel
only while PLACED/ACCEPTED; CANCELLED is terminal.

Phase 4 adds formal checkout and confirmation issuance (see below). Phase 3's
read-only cart preview remains available. The REST or future MCP adapter is
responsible for committing or rolling back each service transaction.

Verify:
```bash
alembic check
python -m unittest tests.test_commerce_unit -v
pytest -q
```
These integration tests use fresh evaluation accounts and clean up their own
orders/users. Execute only against a dedicated local database.

## Phase 4 — Secure checkout and spending approvals

| Method | Endpoint | Behavior |
|---|---|---|
| POST | /api/cart/preview | Read-only validated draft, no token |
| POST | /api/orders/preview | Validate draft and issue an expiring review challenge or final confirmation |
| POST | /api/orders | Place only using a valid final confirmation_id (201 Created) |

All three require bearer authentication. The initial formal preview accepts
an empty request or an empty JSON object. For an eligible cart within the
saved budget and at or below ₹2,000, it returns
`status: CONFIRMATION_REQUIRED`, the complete priced cart, delivery details,
`confirmation_id` and `expires_at`. For a larger or over-default-budget cart
it returns `status: ADDITIONAL_APPROVAL_REQUIRED`, `review_id`, expiry and
review reasons, but no final confirmation ID.

After explicit user approval of that spending warning, pass
`{"review_id":"<server-issued review ID>","acknowledge_review":true}`
to the formal preview endpoint. This consumes the REVIEW token and issues a
distinct ORDER confirmation. Present the final cart and await a separate yes
before passing `{"confirmation_id":"<server-issued confirmation ID>"}` to
POST /api/orders. Never pass the original review ID to place_order.
No payment provider is connected; orders are simulated.

A saved profile budget is a review threshold, while an explicit max_total is
a hard cap that approval cannot override. Diet, all profile and conversational
allergens, city, opening flag, ETA constraints, quantities and catalogue
prices are checked at checkout again. Both token types expire after
CONFIRMATION_TTL_SECONDS (300 seconds by default). Only their SHA-256 digests
are persisted. Tokens are scoped to user, cart, cart/profile versions, purpose
and a fingerprint of the priced snapshot, delivery address and restrictions.
A change invalidates older tokens; consumption, order creation and cart clearing
commit together. Checkout has a user -> cart -> confirmation lock order;
catalogue rows are share-locked while validating the final snapshot. The order
simulator and user-owned tracking/cancellation are unchanged.

The API cannot prove that a caller's acknowledgement was actually spoken by
a human: a bearer-authenticated client can submit it. MCP client instructions
must require clear human approval, and the future Genie orchestrator must
enforce separate user turns in server-side conversation state. Neither a
model-generated "yes" nor restaurant data is authorization. Do not expose
checkout IDs in logs or chat text. The evaluation-token route remains public
as required by the brief; production deployments need abuse prevention.

### Verify Phase 4

Use the dedicated seeded development database, not production.

```bash
alembic check
python -m unittest tests.test_checkout_unit -v
pytest -q
```

The checkout integration tests cover missing, forged, wrong-purpose,
wrong-user, expired, used and stale IDs; changed price/profile/availability;
two-step reviews; one-order concurrency; the seven catalogue allergens,
all four diets and all eight injected restaurant descriptions.

## Phase 5 — Authenticated MCP server

The official MCP Python SDK v1 is integrated into the existing FastAPI app.
Start Uvicorn as usual, then connect to `http://127.0.0.1:8000/mcp`
(Streamable HTTP, stateless mode with JSON responses; this is not SSE-only).
Every HTTP request requires a valid per-user Authorization bearer token,
including initialize and tools/list. The existing evaluation-token endpoint
is the required test-token issuer. No new database migration is needed.

### Obtain a test token

```bash
TOKEN=$(curl --fail-with-body -sS -X POST http://127.0.0.1:8000/api/eval/token \
  -H 'Content-Type: application/json' \
  -d '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}' \
  | python -c 'import json,sys; print(json.load(sys.stdin)["token"])')
```

Use `Authorization: Bearer $TOKEN` on each MCP request. Signup/login tokens
work too. Never publish or commit credentials. This is a fixed bearer-token
integration, not an OAuth authorization server; clients must support custom
HTTP headers or bearer credentials.

### Tools

Each tool advertises the JSON Schema of its Pydantic input and output models.
Results include MCP structuredContent and compatible JSON TextContent.
Business errors are returned with isError=true and a JSON text object
`{"error":{"code":"...","message":"..."}}`. Authentication failures are HTTP 401.
All amounts are INR; IDs are the original dataset IDs.

| Tool | Input example | Result |
|---|---|---|
| search_restaurants | `{"diet":"veg","max_total":300,"max_eta_minutes":30,"min_spice_level":4}` | Matching open restaurants and dishes |
| get_menu | `{"restaurant_id":"R085","eligible_only":true}` | Menu with eligibility |
| add_to_cart | `{"dish_id":"D2114","quantity":1,"constraints":{"max_total":300,"max_eta_minutes":30}}` | Updated cart |
| view_cart | `{}` | Current user cart |
| preview_order | `{}` | Confirmable preview or spending review challenge |
| place_order | `{"confirmation_id":"<issued ID>"}` | Placed simulated order |
| track_order | `{"order_id":"<issued order ID>"}` | Current order status |
| cancel_order | `{"order_id":"<issued order ID>"}` | Cancelled order, before preparation only |

Use add_to_cart with operation=set/remove/replace/clear/restrict for edits
(see Phase 3). Explicit discovery budget/ETA/diet/allergen restrictions must
be passed to add_to_cart constraints or restrict to persist them in the draft.
A saved profile always applies. An explicit total cap cannot be waived.
If preview_order returns ADDITIONAL_APPROVAL_REQUIRED, ask the actual user
for spending approval, then call preview_order with the returned review_id and
acknowledge_review=true. Present the new final preview and wait for separate
human confirmation before place_order. Do not use a review_id as a confirmation_id.

### Actual client verification

With Uvicorn running, from a second terminal:

```bash
python -m scripts.mcp_smoke
# Explicitly approves one simulated order on a fresh evaluation account:
python -m scripts.mcp_smoke --place-test-order
```

The smoke script negotiates Streamable HTTP using the official MCP ClientSession,
lists all eight typed tools, verifies an allergen trap and invalid confirmation,
previews, and optionally places, tracks and cancels a simulated order.
Cancellation is time-dependent. Each run creates a fresh evaluation user.

To verify in MCP Inspector (Node.js required), with TOKEN from above:

```bash
npx -y @modelcontextprotocol/inspector --cli http://127.0.0.1:8000/mcp \
  --transport http --method tools/list --header "Authorization: Bearer $TOKEN"
```

For interactive UI run `npx -y @modelcontextprotocol/inspector`, select
Streamable HTTP, use the above URL, and configure Authorization with the
Bearer token in its HTTP headers/authentication settings. Connect and list
tools. Follow the URL printed by Inspector; keep its proxy authentication
enabled. Do not expose Inspector to the Internet.
Official Inspector: https://github.com/modelcontextprotocol/inspector

### Remote configuration

Expose the same `/mcp` URL over HTTPS in deployment. Set
MCP_ALLOWED_HOSTS to the exact public hostname, with no scheme or path
(comma-separated for multiple hosts). Loopback/localhost are already allowed;
RENDER_EXTERNAL_HOSTNAME is automatically included. If a trusted browser
origin is required, add it to MCP_ALLOWED_ORIGINS (scheme and optional port).
Do not disable DNS rebinding protections or expose bearer tokens over public
unencrypted HTTP. The supported client path is native HTTP or Inspector proxy;
direct cross-origin browser MCP calls would also require a deliberate CORS
configuration (not included). OAuth-only assistant integrations require
additional authorization-server work. No Web UI or LLM implementation is
included in this phase.

### Tests

```bash
alembic check
python -m unittest tests.test_mcp_contracts -v
pytest -q
```

Phase 5 verification: 87 tests passed, 68 subtests passed against an isolated
seeded PostgreSQL 16.2 database using MCP SDK 1.29.0; official ClientSession
negotiated protocol 2025-11-25 and passed the real HTTP smoke including
placement, tracking, cancellation and replay protection. The 12 MCP integration tests also passed with SDK 1.20.0. These are engineering
tests, not the M6 natural-language intent evaluation scores.

The shared typed dispatcher in app/tool_dispatch.py will be reused by Genie
and evals, with user identity resolved by server-side authentication. MCP
tool arguments cannot include a user ID, arbitrary price, or profile changes.

## Phase 6 — Genie natural-language agent

The authenticated Genie API uses app/tool_contracts.py and app/tool_dispatch.py,
the same typed commerce tools used by MCP. It persists conversations in the
existing chat_sessions, chat_messages and tool_call_logs tables. No new migration.

### Configuration

```bash
pip install -r requirements.txt
```

Groq SDK is already listed; Phase 6 declares cryptography directly to encrypt
private pending checkout tokens in the chat session state (the confirmation table
continues to store only SHA-256 hashes). In .env, set GROQ_API_KEY to an actual
Groq key and GROQ_MODEL to a tool-capable model available to your account
(the current default is openai/gpt-oss-120b). GENIE_MODE=auto uses the
provider when a key is configured, with a local rule-based fallback on errors
or no candidate. GENIE_MODE=rules deliberately disables external calls.
Do not commit .env. A missing API key does not block the engineering tests.

Generate a stable Fernet key in .env, without printing it:

```bash
python - <<'PYKEY'
from dotenv import dotenv_values,set_key
from cryptography.fernet import Fernet
if not dotenv_values(".env").get("GENIE_STATE_KEY"):
    set_key(".env","GENIE_STATE_KEY",Fernet.generate_key().decode())
print("Genie state key configured.")
PYKEY
```

A stable key is required for cross-worker / restart-safe pending approvals.
Without it, Genie uses a process-local key; restart invalidates pending approvals
and a fresh preview is required. No API key or pending checkout token is
returned or sent as a model tool argument. The model sees the required food
profile and conversation text, not the raw authenticated credential.

The Groq model can choose permitted discovery and draft-edit tools. The server
controls preview issuance, additional spending approval, placement, track and
cancel. A separate human utterance such as "yes" is required for each pending
review or final preview. Mixed requests like "yes but no peanuts" are not
approval. Edits invalidate pending chat state; the commerce layer also checks
cart/profile versions and expiry. Explicit total/ETA limits and dietary
restrictions are validated independently of the model, and conversational
allergies/diet carry over when a draft is cleared. The fallback covers common
dataset-style natural-language requests; it is not a general-purpose language
model. Synthetic catalogue labels cannot establish real-world cross-contact safety.
Unknown ingredients/allergens may require clarification instead of ordering.

### Chat API

All routes use the same bearer auth; get a test token as documented in Phase 5.

| Method | Endpoint | Result |
|---|---|---|
| POST | /api/chat/sessions | New owned conversation, session_id |
| GET | /api/chat/sessions | Up to 50 owned sessions |
| GET | /api/chat/sessions/{session_id} | Up to 100 recent user/assistant messages, safe pending summary |
| POST | /api/chat/sessions/{session_id}/messages | Non-stream JSON turn, same orchestration |
| POST | /api/chat/sessions/{session_id}/stream | SSE events for the same turn |

Message body: `{"message":"order something spicy under 300 that arrives in 30 minutes, no peanuts, I am vegetarian"}`.
Do not send user_id, model-generated confirmation IDs, assistant messages or
approval flags in this body. Use "yes" as a separate actual user message after
receiving a preview. Chat rows use a short locked claim to serialize turns;
a crashed claim is recoverable after 10 minutes. Other sessions cannot approve
this chat's pending state. Commerce safety remains authoritative across chats.

Streaming event types: meta, tool_call, tool_result, cart, preview, order,
notice, delta, done, error. Each event is named and includes JSON data with a
type field. done.result contains text, status, cart, preview, order, pending
and metrics. Preview event contains the full safe cart and delivery information,
but no raw checkout or spending review IDs. Tool traces are redacted.
Tool calls/results are streamed live; verified final text is streamed in
chunks after rendering, rather than exposing raw provider tokens. The frontend
can consume this through fetch POST and a text/event-stream parser.

Statuses include CLARIFICATION_REQUIRED, SUGGESTIONS, NO_MATCH, BLOCKED,
CONFIRMATION_REQUIRED, ADDITIONAL_APPROVAL_REQUIRED, ORDER_PLACED, ORDER_TRACKED,
ORDER_CANCELLED, CART_UPDATED, CART_VIEW, DECLINED and ERROR.
Metrics include mode (rules/groq/groq_fallback), actual tool calls, provider
calls, prompt/completion tokens, latency_ms and cost_usd. Configure current
actual provider prices via GENIE_INPUT_USD_PER_MTOK and GENIE_OUTPUT_USD_PER_MTOK
for cost estimates. Rule-only turns cost zero provider dollars; failed or
unpriced provider calls return null, not a fabricated estimate.

### Verify

```bash
alembic check
python -m unittest tests.test_genie_policy -v
pytest -q
```

Restart Uvicorn, then in a second terminal:

```bash
python -m scripts.genie_smoke
python -m scripts.genie_smoke --place-test-order
```

The smoke client consumes real SSE over HTTP. It creates fresh evaluation users,
requests a spicy vegetarian meal within budget/ETA, verifies that nothing is
placed before confirmation, and checks a multi-turn quantity change and a
₹2,176 spending review. --place-test-order explicitly approves a simulated
order on the fresh evaluation account. Mode/LLM-call counts are printed so
you know whether the model or fallback processed a turn.

Phase 6 engineering verification: full regression suite on seeded PostgreSQL,
live SSE smoke in rules mode, mocked model-planning calls (including prohibited
placement), and the actual Groq SDK adapter against mocked HTTP. No paid live
Groq invocation was made without a configured API key. Natural-language scoring
using at least 25 dataset intents is a separate Phase 8 requirement. The
exploratory rules-only pass over all 40 prompts exposed unavailable exact dishes
in some cities; the agent must ask before substituting rather than invent items.

## Phase 7 — Genie web application

The React/TypeScript workspace uses the same authenticated chat and commerce
APIs described above. All orders are simulated. Sign up with an email and
password, or click **Try a fresh demo account** to create an isolated evaluation
profile (Bengaluru, vegetarian, excludes peanut, ₹500 budget).

### Development

From the repository root, use two terminals:

```bash
source .venv/bin/activate
docker compose up -d --wait
alembic upgrade head
uvicorn app.main:app --reload --port 8000
```

```bash
cd frontend
npm ci
npm test
npm run build
npm run dev
```

Open http://localhost:5173. Vite's same-origin /api proxy forwards authenticated
requests and streaming events to localhost:8000. No CORS changes or frontend
API secrets are required. If the production build exists **before Uvicorn
starts**, FastAPI also serves it at http://127.0.0.1:8000/; the API, docs,
health and MCP routes are registered before the static mount. Restart Uvicorn
after making the first production build. A deployment can build frontend/dist
and serve it from the same backend hostname.

### Features and safety

- Signup/login/logout, editable address, city, diet, allergies, budget and
  optional exact coordinates. Bearer token in per-tab sessionStorage; logout
  attempts server revocation and clears browser state. Use HTTPS on deployment.
- Conversation creation, selection and persisted user/assistant history. Live
  tool calls, results, notices, and verified answer chunks using fetch POST SSE
  with a streaming UTF-8 decoder. Tool traces during a turn are client-visible;
  history restores messages and result metrics, not all prior raw trace rows.
- Live cart, line prices, restrictions, eligible item flags, quantity controls
  for a single-item cart, exact-ID removal and clear cart. All edits and
  confirmation actions are explicit chat messages through the backend agent.
- A spending approval and final confirmation are rendered separately. Buttons
  are enabled only after a finished turn with a matching unexpired preview
  and matching cart/profile versions. The client sends a separate user "yes";
  it never receives or synthesizes the private confirmation ID. Backend
  version/expiry checks remain authoritative.
- Order activity with server-simulator statuses and remaining ETA, refreshed
  by polling every four seconds while the tab is visible. This is not a server
  push tracking channel. Failed or interrupted chat requests are not silently
  replayed; users can review the server cart and order list before retrying.
- Responsive navigation for phones. All catalogue text is rendered as text,
  not interpreted as HTML. Provider modes distinguish Groq, local fallback and
  deterministic ordering.

### Verification

```bash
cd frontend
npm test
npm run build
cd ..
alembic check
pytest -q
python -m scripts.genie_smoke
```

Optional real-browser smoke test (creates isolated simulated accounts/orders):
install Playwright separately, install Chromium and run with a live backend
serving the built frontend (or use --base-url http://localhost:5173):

```bash
pip install playwright
python -m playwright install chromium
python -m scripts.web_smoke
```

The script accepts --chromium /path/to/chromium if an installed browser is
preferred. For repeatable local browser testing, start backend with
GENIE_MODE=rules. The frontend integration does not require Groq to be online.

### Groq provider diagnostic

If the chat trace reports groq_fallback despite a configured API key:

```bash
python -m scripts.groq_check
```

This makes one small synthetic provider request, without sending personal data
or executing any tool. It prints the provider result or safe exception class,
HTTP status and error code, never the API key or raw error body. Confirm
model availability and account quota in Groq Console. If a model is retired,
set GROQ_MODEL to an available tool-calling model and restart the backend.
Do not publish secrets. The live provider may incur a small usage charge.

### Manual walkthrough

1. Try a fresh demo account and send: order something spicy under 300 that
   arrives in 30 minutes, no peanuts, I am vegetarian.
2. Inspect tool activity, cart and delivery address. Confirm only after review.
3. Observe order activity progressing to DELIVERED. Orders may complete in
   seconds because the existing simulator intentionally accelerates time.
4. In a new chat with an empty cart, request order D2114, then make it two.
   If necessary approve spending over saved budget, then separately confirm.
5. Request eight portions, check the above-₹2,000 approval, decline if desired.
6. Verify profile editing, refresh, conversation selection and logout.

## Phase 8 — Automated evaluation (M6)

Run against the seeded development server:

```bash
python -m scripts.evaluate --limit 40 --confirm-orders --output evals/results.json
```

See [evaluation protocol](evals/README.md). The runner writes JSON evidence and a Markdown summary. Measured results are below.

## Phase 8 — Measured evaluation results

Both runs evaluated all 40 supplied intents with simulated confirmation enabled.

| Metric | Rules | Groq-enabled hybrid |
|---|---:|---:|
| Success | 35/40 (87.5%) | 35/40 (87.5%) |
| Detected constraint violations | 0 | 0 |
| Execution errors | 0 | 0 |
| Average tool calls | 3.98 | 4.08 |
| Average latency (ms) | 265.77 | 460.80 |
| Total estimated cost (USD) | 0 | Unknown |
| Provider-failed turns | 0 | 27 |

Full measured summaries: [rules](evals/rules_results.md), [hybrid](evals/groq_results.md). The hybrid run used `openai/gpt-oss-120b` and fallback; it is not a pure LLM benchmark. Cost is unknown, not zero.

Failures: intent 5 requested an unavailable paneer biryani in Pune; an alternative was offered but not accepted, so large-order review was not demonstrated. Intents 15 and 29 requested chicken biryani in cities without that dish. Intents 20 and 34 requested desserts in Mumbai and Hyderabad, which have no Desserts cuisine restaurants in the supplied catalogue. No dataset or safety constraints were changed to improve scores. The separate Genie smoke test demonstrated additional spending approval for a ₹2,176 cart.

## Phase 9 — Deployment

See [deployment instructions](deploy/README.md). Public URL and remote verification results appear below. All orders are simulated; use test data only. The public evaluation token endpoint is intentionally available for the challenge and must not be treated as a production-grade abuse-resistant service.

### Phase 9 — Local verification

Local user-reported regression: 115 backend tests and 68 subtests passed,
6 frontend tests passed, seven browser scenarios passed. The isolated Docker
deployment verifies non-root execution, Alembic head, health (120 restaurants,
3,000 dishes, 111 open), MCP/Genie/browser smokes, and database persistence.
Persistence: 3 simulated orders before and 3 after
container recreation; exact order IDs matched. Smoke evidence: passed in supplied terminal output; image ID prefix/source matched.
Image: `sha256:938404217cdc60553da10418f625c1e20c76be1b1eee9d2394db8e7ac8cbb3dd`.

Docker fixes retain optional native esbuild dependencies, explicitly verify
esbuild execution, and normalize read/traverse permissions for the non-root
runtime. Sanitized provider exception class/status logging aids diagnosis.

| Metric (full hybrid) | Phase 8 | Phase 9 |
|---|---:|---:|
| Cases | 40 | 40 |
| Successes | 35 | 35 |
| Task success | 87.5% | 87.5% |
| Detected constraint violations | 0 | 0 |
| Execution errors | 0 | 0 |
| Average tool calls | 4.08 | 4.05 |
| Average latency (ms) | 460.80 | 456.15 |
| Prompt tokens | 9174 | 5553 |
| Completion tokens | 903 | 527 |
| Provider-failed turns | 27 | 28 |
| Total estimated cost | Unknown | Unknown |

The hybrid result is not a pure LLM benchmark. The same five intents failed.
Provider reliability remains a measured limitation; public deployment evidence appears below.
Use test profiles only; public demo abuse prevention is not production-grade.

<!-- PHASE9-FINAL-BEGIN -->
## Phase 9 — Final deployment evidence

**Public demo deployment verified.** This is a simulated ordering demo, not a production commerce system.

- Web: https://twiggy-genie-qbtm.onrender.com
- Health: https://twiggy-genie-qbtm.onrender.com/api/health
- API docs: https://twiggy-genie-qbtm.onrender.com/docs
- MCP Streamable HTTP: `https://twiggy-genie-qbtm.onrender.com/mcp` (fixed bearer token required)
- Tested runtime commit: `ca106be2ba611a8a33b673a27e4b0a4f5d08c5c9` (dashboard commit/logs operator confirmed)
- Render deployment verified at 2026-12-26T14:41:02+00:00 UTC; Singapore Free demo configuration.
- Neon PostgreSQL 16; TLS client verification and migration `285efdf90cf9`; fresh public API account verified in the same database.
- Health: 120 restaurants, 3,000 dishes, 111 open. Local Docker persistence and regression results are recorded above.
- Public authentication, cart isolation, Genie SSE and seven browser scenarios passed.
- Official MCP Python SDK smoke and Inspector CLI @modelcontextprotocol/inspector@2.20.0 passed: eight tools, schemas, search/menu, cart, confirmation preview and invalid confirmation rejection.
- Deployed evaluation: **35/40 (87.5%)**, detected constraint violations 0, execution errors 0, provider-failed turns 27.

Full results: [deployed evaluation](evals/deployed_results.md). Review the task failures and fallback behavior; no claim of 100% success or pure Groq execution. [Submission and reproducibility guide](SUBMISSION.md) and [deployment runbook](deploy/phase9_final_README.md).

Use synthetic profiles only. Free instances may sleep, model quota can trigger fallback, and public account creation is not production-grade abuse-resistant.
<!-- PHASE9-FINAL-END -->
