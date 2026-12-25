# Twiggy Genie — Phases 0–4

This is a development starter, **not a finished competition submission**. It includes the exact supplied catalogue and intents, initial SQLAlchemy model declarations, Alembic configuration, a validated PostgreSQL seed script, database checks and a Vite health-check frontend, and authenticated account/profile APIs.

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

## Next phases

Authentication, user profiles, catalogue discovery, carts, order lifecycle and secure checkout are implemented through Phase 4. Authenticated MCP, Genie agent, full UI, evaluations and deployment are upcoming phases. Add them only after verifying the foundation. Do not deploy or present this starter as production-ready.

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
