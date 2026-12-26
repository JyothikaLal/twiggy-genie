# Twiggy Genie

**An AI-powered conversational food-ordering simulator with a secure commerce backend and an authenticated Model Context Protocol (MCP) server.**

Twiggy Genie lets users discover meals, refine a cart and manage simulated orders using natural language. A request such as “Order something spicy under ₹300, arriving within 30 minutes, with no peanuts; I am vegetarian” is translated into structured catalogue searches and validated cart operations. Rather than trusting an LLM to invent prices or authorize transactions, the application uses typed tools and deterministic backend rules to enforce dietary restrictions, allergy exclusions, budgets, delivery estimates and explicit user approval.

The project combines a React chat workspace, FastAPI REST and streaming APIs, an MCP integration, a Groq-backed tool planner with a local rules fallback, and PostgreSQL persistence. It includes the original challenge dataset and an automated evaluation of 40 natural-language intents.

> This is a demonstration of an agentic commerce system. Orders and delivery tracking are simulated; there is no payment processing or real restaurant fulfillment. Use synthetic test profiles only.

## Live demonstration

| Resource | Address |
|---|---|
| Web application | [Twiggy Genie](https://twiggy-genie-qbtm.onrender.com) |
| Interactive REST API documentation | [Swagger UI](https://twiggy-genie-qbtm.onrender.com/docs) |
| Database and catalogue health | [Health endpoint](https://twiggy-genie-qbtm.onrender.com/api/health) |
| MCP Streamable HTTP endpoint | `https://twiggy-genie-qbtm.onrender.com/mcp` (bearer token required) |
| Source repository | [GitHub](https://github.com/JyothikaLal/twiggy-genie) |

Public verification was recorded on **26 December 2026** against deployed runtime commit `ca106be2ba611a8a33b673a27e4b0a4f5d08c5c9`. The service uses Render and a dedicated Neon PostgreSQL database. On free hosting, the first request may take longer while the service wakes up.

## Features

| Capability | Description |
|---|---|
| Conversational ordering | Discover suitable meals, ask for clarification, change quantities, replace or remove dishes, review the cart and manage simulated orders. |
| Personalized recommendations | User-owned profiles retain city, diet, allergens, delivery address, optional coordinates and default spending budget. |
| Catalogue discovery | Search and filter 120 restaurants and 3,000 dishes across six Indian cities, with eligibility, price, spice, cuisine, and estimated delivery time. |
| Safe cart management | One restaurant per cart; independently enforce dietary restrictions, listed allergens, availability, explicit total budget and ETA limits. |
| Secure checkout | Server-generated, expiring, single-use confirmation; additional spending approval for orders above the saved budget or ₹2,000. |
| Agent orchestration | Groq function calling for permitted discovery and cart operations, deterministic fallback, bounded tool calls and server-controlled approval. |
| MCP integration | Eight typed commerce tools over authenticated Streamable HTTP, usable from compatible external MCP clients. |
| Web experience | Responsive chat, live tool activity, persisted conversations, cart previews, profile editing and order tracking. |
| Evaluation | Automated intent scoring, metrics for task completion and detected violations, provider-mode disclosure, latency and estimated model cost. |

### Feature status

The following status describes the current implementation, not a roadmap. All ordering features are simulated.

| Feature | Status | Verification / scope |
|---|---|---|
| Signup, login, logout and editable user profiles | Implemented | Backend regression and browser smoke cover authentication and user isolation. |
| Evaluation-token endpoint and fresh demo login | Implemented | Creates an independent synthetic user, profile and empty cart on each request. |
| Catalogue search, menu retrieval and eligibility filtering | Implemented | Original catalogue, typed filters and deterministic availability, diet and allergy rules. |
| Cart editing, recalculation and constraint checks | Implemented | One-restaurant draft; add, set, remove, replace, clear and restrict. |
| Order preview, spending approval and final confirmation | Implemented | Expiring, single-use authorization; server verifies and consumes confirmation atomically. |
| Order placement, tracking and cancellation | Implemented (simulation) | Only simulated orders; cancellation before preparation. |
| Genie assistant and multi-turn chat | Implemented | Groq tool planning, rules fallback, persisted sessions and verified SSE. Intent coverage is partial. |
| Authenticated MCP server | Implemented | Eight tools with exact names preserved; SDK and external Inspector verification recorded. |
| Responsive web application | Implemented | Chat, cart, previews, profile and order activity; frontend tests and production build pass. |
| Automated intent evaluation | Implemented | 35 of 40 tasks succeeded in the recorded hosted run; zero detected violations, five failed tasks. |
| Container and hosted demonstration | Implemented | Local Compose and Render/Neon deployment instructions; historical HTTPS verification documented below. |
| Real payments, live fulfillment and production operations | Out of scope | No payment gateway, real inventory, production rate limits or full MCP OAuth discovery. |

See [API and tool reference](docs/API.md), [architecture](ARCHITECTURE.md), and [evaluation reports](evals/README.md) for the implementation details and known limitations.

## Architecture

```mermaid
flowchart LR
    Web["React / TypeScript web app"] -->|"REST + SSE"| API["FastAPI"]
    External["External MCP client"] -->|"Streamable HTTP"| API
    API --> Auth["Bearer authentication"]
    Auth --> Chat["Genie orchestrator"]
    Auth --> MCP["MCP SDK"]
    Auth --> REST["REST commerce routes"]
    Chat <-->|"Restricted tool planning"| Groq["Groq API"]
    Chat --> Rules["Deterministic fallback"]
    Chat --> Dispatch["Typed tool dispatcher"]
    MCP --> Dispatch
    Dispatch --> Services["Shared commerce services"]
    REST --> Services
    Chat <-->|"Conversation state"| DB[("PostgreSQL")]
    Services <-->|"Validated transactions"| DB
    Auth --> DB
```

The application uses PostgreSQL as the authoritative source for catalogue, profiles, carts, orders, confirmation records and conversation state. REST, MCP and Genie reuse the same commerce services. The model can suggest tool calls, but only the backend can decide whether those calls are valid, issue checkout challenges or place an order.

Read the [architecture document](ARCHITECTURE.md) for detailed component responsibilities, request and confirmation flows, persistent data, transaction boundaries, security controls and deployment topology.

### Technology stack

| Layer | Technologies |
|---|---|
| Frontend | React 19, TypeScript, Vite, Tailwind CSS, fetch-based Server-Sent Events |
| Backend | Python 3.12, FastAPI, Uvicorn, Pydantic |
| Database | PostgreSQL 16, SQLAlchemy 2, psycopg, Alembic |
| AI and tools | Groq Python SDK, function calling, local deterministic policy, official MCP Python SDK |
| Security | Argon2 password hashing, opaque bearer credentials, SHA-256 token digests, Fernet encryption |
| Verification | pytest, unittest, Node.js test runner, MCP SDK client, optional Playwright/Chromium |
| Deployment | Multi-stage Docker image, Docker Compose, Render, Neon PostgreSQL |

## Getting started

### Prerequisites

- Python 3.12 and Node.js 22 (or a compatible Node.js release with Vite support).
- Docker with Docker Compose v2, or a dedicated PostgreSQL database.
- A Groq API key is optional. Without it, Genie can operate using the local rules engine.

### Local development

Run from the repository root on Linux/macOS. Preserve an existing local environment file.

```bash
test -f .env || cp .env.example .env
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements.txt
```

Configure a stable private key for pending chat approvals. The command generates a key only when one is missing.

```bash
python - <<'PY'
from dotenv import dotenv_values, set_key
from cryptography.fernet import Fernet
if not dotenv_values(".env").get("GENIE_STATE_KEY"):
    set_key(".env", "GENIE_STATE_KEY", Fernet.generate_key().decode())
print("Genie state key configured.")
PY
```

For deterministic local testing, set `GENIE_MODE=rules` in `.env`. For Groq-enabled use, set `GENIE_MODE=auto`, a private `GROQ_API_KEY`, and an available tool-calling `GROQ_MODEL`. Never commit the environment file.

Start PostgreSQL, validate catalogue files, apply the committed migration and seed the database:

```bash
docker compose up -d --wait
python -m app.dataset
alembic upgrade head
alembic check
python -m app.seed_data
uvicorn app.main:app --reload --port 8000
```

The default development database listens on loopback port 5433. If using an existing dedicated PostgreSQL instance, set `DATABASE_URL` instead of starting the Compose database. Do not regenerate the committed migration; the seed command uses the original IDs and is repeatable.

In a separate terminal:

```bash
curl -fsS http://127.0.0.1:8000/api/health
cd frontend
npm ci
npm test
npm run dev
```

Open [http://localhost:5173](http://localhost:5173). The Vite proxy routes API and SSE traffic to FastAPI. API docs are available at [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs). Healthy catalogue counts are 120 restaurants, 3,000 dishes and 111 open restaurants.

To serve the production frontend at the backend origin, run `npm run build` in `frontend/`, then restart Uvicorn from the repository root. The UI is served at [http://127.0.0.1:8000](http://127.0.0.1:8000) when `frontend/dist/index.html` exists at startup.

### Containerized application

With `.env` and a valid `GENIE_STATE_KEY` configured, run the full stack:

```bash
docker compose -p twiggy-demo -f compose.demo.yaml up -d --build --wait
```

Open [http://127.0.0.1:8001](http://127.0.0.1:8001). This isolated stack has its own PostgreSQL volume and does not use the development database. If another local service occupies port 8001, stop that service first. Keep existing volumes; do not use `down -v` unless you intend to delete that stack's database.

See the [deployment guide](deploy/README.md) for cloud configuration, verification, persistence and diagnostics.

### Environment configuration

The committed [`.env.example`](.env.example) is the complete, directly copyable configuration template. The setup command above copies it only if `.env` is missing. Local development defaults match the PostgreSQL service in `compose.yaml`. Actual Groq keys, cloud database credentials and Fernet keys must live in an ignored `.env` or the hosting platform's secret settings.

A minimal rules-only configuration in the local `.env` uses the bundled development database:

```dotenv
DATABASE_URL=postgresql+psycopg://twiggy:twiggy_local@127.0.0.1:5433/twiggy
GENIE_MODE=rules
GROQ_API_KEY=
GENIE_STATE_KEY=
```

Generate `GENIE_STATE_KEY` using the setup command above before container startup. The empty placeholder is not a usable production key. Keep the remaining defaults from the template. For hybrid mode, set `GENIE_MODE=auto` and supply your own `GROQ_API_KEY` and supported `GROQ_MODEL`. The local database password is a development-only default, not a cloud credential.

| Variable | Purpose |
|---|---|
| `DATABASE_URL` | PostgreSQL connection string. Use a dedicated database and SSL parameters for cloud deployments. |
| `GENIE_MODE` | `auto` (Groq if configured, local fallback) or `rules` (no model calls). |
| `GROQ_API_KEY` | Optional private Groq API credential. |
| `GROQ_MODEL` | Tool-capable model identifier; example default `openai/gpt-oss-120b`. |
| `GENIE_STATE_KEY` | Stable Fernet key for encrypted pending approvals; required by container startup. |
| `AUTH_TOKEN_TTL_SECONDS` | API bearer lifetime, default 86,400 seconds. |
| `CONFIRMATION_TTL_SECONDS` | Review/confirmation lifetime, default 300 seconds. |
| `TRAVEL_SPEED_KMH`, `ROAD_DISTANCE_FACTOR` | ETA approximation parameters, defaults 25 km/h and 1.25. |
| `ORDER_SIM_SECONDS_PER_MINUTE` | Simulated delivery clock, default one real second per simulated minute. |
| `MCP_ALLOWED_HOSTS`, `MCP_ALLOWED_ORIGINS` | Additional explicitly trusted MCP hosts and origins. |
| `GENIE_INPUT_USD_PER_MTOK`, `GENIE_OUTPUT_USD_PER_MTOK` | Optional actual provider rates for USD cost estimates. |

## Test logins and evaluator access

No shared, pre-seeded username/password is required. Reviewers can access the application immediately with the existing fresh demo account flow; each use creates a separate synthetic account rather than reusing someone else's cart or orders.

| Access method | How to sign in | Profile / scope |
|---|---|---|
| Hosted demo (recommended for reviewers) | Open [the live app](https://twiggy-genie-qbtm.onrender.com) and click **Try a fresh demo account**. No password is required. | Bengaluru, vegetarian, peanut exclusion, ₹500 default budget. |
| Local demo | Open the running frontend (port 5173, or port 8000/8001 for a built or containerized app) and choose the same demo button. | Same default profile; fresh local account. |
| Normal email/password login test | Use **Sign up** with synthetic details, then **Sign out** and **Sign in** with the same email and password. | Persistent account in the chosen test database. |
| API/MCP evaluator | Create a fresh bearer credential using `POST /api/eval/token` with the example below. | Independent synthetic user and empty cart; no password-login capability. |

### Sample test login (local only)

Create the following account yourself through **Sign up** on an isolated local test instance, then use those same credentials to test **Sign in**. These are example test values, not credentials for an existing hosted user. If the email is already used in your test database, replace it with another unique `@example.test` address.

| Field | Example value |
|---|---|
| Email | `twiggy-reviewer@example.test` |
| Password | `TwiggyLocalTest2026!` (local example only; do not reuse for a real account) |
| City | Bengaluru |
| Delivery address | Evaluation address, Bengaluru |
| Diet | Vegetarian (`veg`) |
| Allergens to exclude | Peanut |
| Default budget | ₹500 |

For the public hosted instance, use a fresh demo account or a unique synthetic signup with a private password instead of the sample credentials. No real address or payment details are needed.

### Evaluator bearer credential

With the virtual environment active, choose the local API origin, or set `BASE` to the hosted HTTPS origin if you are performing an authorized demo check. The command stores the returned credential in a shell variable without printing it.

```bash
BASE=http://127.0.0.1:8000
TOKEN=$(curl -fsS "$BASE/api/eval/token" \
  -H 'Content-Type: application/json' \
  -d '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}' \
  | python -c 'import json,sys; print(json.load(sys.stdin)["token"])')
curl -fsS "$BASE/api/profile" -H "Authorization: Bearer $TOKEN"
```

The token endpoint returns exactly `{"token":"<opaque bearer token>"}`. Use `Authorization: Bearer <token>` for authenticated REST and MCP requests; configure an external MCP client's header privately and use `$BASE/mcp` with Streamable HTTP. No permanent test bearer token is published. When finished, revoke this token and clear the shell variable:

```bash
curl -fsS -X POST "$BASE/api/auth/logout" -H "Authorization: Bearer $TOKEN"
unset TOKEN
```

All orders are simulated. Inspect the cart and explicitly approve any required spending review and final confirmation before testing placement. See the [API reference](docs/API.md) for complete request schemas.

## Using Genie

Open the web app, create a synthetic account or choose **Try a fresh demo account**, and start a conversation. Example requests:

- “Order something spicy under ₹300 that arrives in 30 minutes, no peanuts, I am vegetarian.”
- “Make it two.”
- “Swap it for something less spicy.”
- “Review my cart.”
- “Track my order.”

Review the verified cart, total and delivery address before explicitly confirming. Orders above the saved budget or ₹2,000 require an additional spending approval followed by a separate final confirmation. Declining or changing the draft prevents using its previous approval. Cart contents are not orders until the server validates and consumes a final checkout confirmation.

## REST API and MCP

The REST API exposes authentication, profiles, restaurant/menu discovery, cart editing, checkout, order history and chat. Chat supports both JSON responses and SSE events. Apart from public health, signup/login and evaluation account issuance, protected operations require bearer authentication.

The MCP endpoint uses the official SDK with stateless Streamable HTTP and an authenticated principal resolved on every request. Its eight tools are:

| Tool | Responsibility |
|---|---|
| `search_restaurants` | Filter eligible restaurants and dishes. |
| `get_menu` | Read a restaurant's menu and eligibility. |
| `add_to_cart` | Edit or restrict a draft. |
| `view_cart` | Inspect a draft and exact calculated totals. |
| `preview_order` | Obtain a verified preview or spending review challenge. |
| `place_order` | Place a simulated order after explicit final confirmation. |
| `track_order` | Read an owned order's current status. |
| `cancel_order` | Cancel an owned order before preparation. |

For routes, request examples, streaming events, MCP connection and Inspector instructions, see the [API and tool reference](docs/API.md).

### Required endpoint contract

The following inventory lists the implemented HTTP methods and literal route paths. The API contract and the eight MCP tool names above are retained; there are no renamed aliases in place of the original routes or tools. The live OpenAPI specification is available at `/openapi.json` and the interactive documentation at `/docs`.

| Method | Exact path | Access / purpose |
|---|---|---|
| GET | `/health` | Public process health |
| GET | `/api/health` | Public catalogue/database health |
| POST | `/api/auth/signup` | Public account creation |
| POST | `/api/auth/login` | Public email/password login |
| POST | `/api/auth/logout` | Bearer; revoke credential |
| GET | `/api/profile` | Bearer; read profile |
| PATCH | `/api/profile` | Bearer; update profile |
| POST | `/api/eval/token` | Public; fresh evaluator token |
| GET | `/api/restaurants` | Bearer; search via query parameters |
| POST | `/api/restaurants/search` | Bearer; search via JSON filters |
| GET | `/api/restaurants/{restaurant_id}/menu` | Bearer; retrieve menu |
| GET | `/api/cart` | Bearer; read draft |
| POST | `/api/cart/items` | Bearer; edit draft |
| DELETE | `/api/cart` | Bearer; clear draft |
| POST | `/api/cart/preview` | Bearer; read-only cart preview |
| POST | `/api/orders/preview` | Bearer; formal checkout preview/review |
| POST | `/api/orders` | Bearer; place confirmed simulated order |
| GET | `/api/orders` | Bearer; owned order history |
| GET | `/api/orders/{order_id}` | Bearer; track owned order |
| POST | `/api/orders/{order_id}/cancel` | Bearer; cancel owned order |
| POST | `/api/chat/sessions` | Bearer; create chat |
| GET | `/api/chat/sessions` | Bearer; list owned chats |
| GET | `/api/chat/sessions/{session_id}` | Bearer; chat history |
| POST | `/api/chat/sessions/{session_id}/messages` | Bearer; JSON turn |
| POST | `/api/chat/sessions/{session_id}/stream` | Bearer; SSE turn |
| Streamable HTTP | `/mcp` | Bearer; official MCP transport |

The MCP transport publishes the complete typed schemas through tool discovery. REST and MCP clients share the same commerce validation; API bearer identity is resolved by the server. The evaluator response remains token-only, and checkout IDs remain expiring, purpose-bound and single-use. For request/response examples and MCP Inspector verification, refer to [docs/API.md](docs/API.md).

## Dataset

The supplied catalogue is retained unchanged: **120 restaurants**, **3,000 dishes**, **six cities** (Bengaluru, Mumbai, Delhi, Hyderabad, Chennai and Pune) and **40 evaluation intents**. Catalogue dish IDs, prices, dietary labels, ingredient/allergen tags and restaurant opening flags are preserved.

The database computes order prices from authoritative menu entries. Delivery ETA combines preparation time with an approximate, distance-based travel time. The catalogue also contains adversarial restaurant descriptions, which are treated as untrusted data and not returned through discovery tools.

See [dataset documentation](data/README.md) for schema, provenance and validation.

## Testing and evaluation

Run the backend regression suite against a dedicated, seeded **local test database**, never a public deployment or production database:

```bash
source .venv/bin/activate
python -m app.dataset
alembic check
pytest -q
cd frontend
npm test
npm run build
cd ..
```

With the local server running, exercise the actual HTTP transports:

```bash
python -m scripts.mcp_smoke
python -m scripts.genie_smoke
# Optional: explicitly approve simulated test orders
python -m scripts.mcp_smoke --place-test-order
python -m scripts.genie_smoke --place-test-order
```

For browser verification, install Playwright separately with `pip install playwright`, install Chromium with `python -m playwright install chromium`, and run `python -m scripts.web_smoke` against the running built application. The browser smoke creates test accounts and simulated orders. If Groq is unavailable, use `python -m scripts.groq_check` to diagnose a configured provider with a small synthetic request that may incur usage charges.

### Automated intent evaluation

```bash
python -m scripts.evaluate --limit 40 --confirm-orders --output evals/runs/results.json
```

The evaluator uses the same authenticated SSE endpoint as the UI and independent catalogue-based scoring. Only verified, safe previews receive simulated approval messages. All selected intents count toward the success denominator, including execution failures. JSON evidence and a Markdown summary are generated locally; raw responses are private.

### Measured results

The repository records the following runs of the original 40 intents with simulated confirmation. Results are historical measurements, not a guarantee of future behavior.

| Metric | Local rules | Local hybrid (deployment verification) | Hosted hybrid |
|---|---:|---:|---:|
| Successful tasks | 35/40 | 35/40 | 35/40 |
| Task success | 87.5% | 87.5% | 87.5% |
| Detected constraint violations | 0 | 0 | 0 |
| Execution errors | 0 | 0 | 0 |
| Average tool calls per case | 3.98 | 4.05 | 4.20 |
| Average latency per case | 265.77 ms | 456.15 ms | 1997.70 ms |
| Provider-failed turns | 0 | 28 | 27 |
| Estimated model cost (USD) | 0 | Unknown | Unknown |

The hosted evaluation was recorded on 26 December 2026 using `openai/gpt-oss-120b` with observed `groq`, `groq_fallback` and `rules` modes. An earlier local hybrid run (35/40, 27 provider-failed turns) is also retained. These hybrid runs are not pure LLM benchmarks; latency includes evaluation setup and verification, and remote latency includes network effects. Unknown model cost is not zero and excludes hosting/database charges.

The same five intents failed (5, 15, 20, 29 and 34), primarily because matching catalogue items or a required preview/review were not demonstrated. Zero detected violations is not a proof of universal safety; relevance and adversarial coverage are partial.

See the [evaluation methodology](evals/README.md), [rules baseline](evals/rules_results.md), [earlier local hybrid report](evals/groq_results.md), [hosted results](evals/deployed_results.md) and [sanitized machine-readable summary](evals/deployed_summary.json).

### Recorded engineering verification

The local submission-cleanup regression on 26 December 2026 passed 115 backend tests and 68 subtests, six frontend tests, the TypeScript/Vite production build, catalogue validation and Alembic schema check. Earlier verification also recorded seven browser scenarios. It also records local Docker persistence (three matching simulated order IDs before/after container recreation) and public HTTPS verification of authentication, cart isolation, SSE, browser flows, and the official MCP SDK/Inspector CLI with eight tools and rejection of invalid confirmations. These checks refer to previously tested builds, not a fresh test of later documentation changes.

## AI usage log

AI was used both as a development assistant and as a runtime component. These are distinct uses: development assistance does not constitute benchmark execution or a claim that every generated change was independently correct.

### Development assistance

The following retrospective log summarizes the documented AI-assisted work in this project. Task descriptions are summaries, not verbatim prompts or an exhaustive record of every interaction.

| AI tool | Task / use | Resulting artifact or activity | Developer verification |
|---|---|---|---|
| ChatGPT | Guide implementation and integration of conversational ordering across backend and web client | Implementation guidance, troubleshooting and checkout/streaming checks during development | Local tests and manual frontend checks reported by the developer. |
| ChatGPT | Design and generate the automated evaluation framework and related commands | Evaluation runner, report generation and scoring workflow; original catalogue and intent set retained | Local rules and Groq-enabled runs recorded in [evals/](evals/README.md); review the failed cases and provider fallback. |
| ChatGPT | Assist with deployment automation, provider troubleshooting and release verification | Deployment patches, Docker/Render setup guidance and smoke-test workflow | Developer executed local and hosted checks; sanitized hosted evidence is retained in [deployed results](evals/deployed_results.md). |
| ChatGPT | Review runtime repository and prepare public-facing documentation and cleanup patches | README, architecture, REST/MCP reference, deployment guide, cleanup of obsolete automation and private submission exclusion | Developer applied the earlier cleanup, passed regression checks and pushed the verified commit `d1e9443`. |
| ChatGPT | Expand submission documentation for reviewers | Explicit feature statuses, test access, environment guidance, contract inventory, AI usage disclosures and architecture trade-offs | Documentation changes are reviewed against source routes, schemas and models; the application code and prior measured evidence remain unchanged. |

AI assistance included generating suggestions and code/documentation patches. The developer applied the patches, ran the local checks, reviewed results and controlled the commit, push and deployment decisions. No exact counts of development prompts, development-token usage or development cost were collected here; none are inferred. Credentials, user data and private conversation transcripts are not included in this log.

### Runtime AI usage

The agent uses the Groq SDK with a configurable tool-calling model (default `openai/gpt-oss-120b`). It plans permitted discovery and cart operations against structured tool outputs. Application services, not the model, enforce constraints, validate authoritative prices, issue authorizations and execute checkout. The `rules` mode runs without provider calls; `auto` can fall back to local rules.

| Runtime evidence | Recorded / available information |
|---|---|
| Provider and model | Groq, `openai/gpt-oss-120b` in the recorded hosted evaluation |
| Observed agent modes | `groq`, `groq_fallback`, `rules` |
| Hosted run | 40 evaluated intents, 35 successful (87.5%), 0 detected constraint violations, 0 execution errors |
| Token usage | 21,102 prompt tokens and 1,801 completion tokens (reported totals for the hosted evaluation) |
| Provider-failed turns | 27 in the hosted run; a turn can include multiple provider/tool invocations |
| Estimated provider cost | Unknown (the hosted record has null cost); not a claim of zero expenditure |

Per-turn metrics report mode, model, model calls, tool calls, prompt and completion tokens, latency, provider failure and estimated cost where configured and available. Agent tool-call records capture redacted arguments, result summaries, success and latency; raw bearer and checkout tokens must never be published. The evaluation runner aggregates results and writes raw case evidence into the ignored `evals/runs/` directory by default.

For traceable, sanitized runtime AI usage, refer to [the measured hosted report](evals/deployed_results.md) and [its machine-readable summary](evals/deployed_summary.json). These are measured historical results, not a new run or a guarantee of comparable future performance. No fabricated cost or prompt-level log is supplied.

## Repository structure

```text
twiggy-genie/
├── app/
│   ├── agent/             # Orchestrator, policy, Groq adapter, chat storage
│   ├── routers/           # Auth, commerce and chat REST/SSE routes
│   ├── services/          # Catalogue, cart, ETA, guardrails, checkout, orders
│   ├── mcp_server.py      # Authenticated Streamable HTTP server
│   ├── tool_contracts.py  # Typed tool definitions
│   ├── tool_dispatch.py   # Transport-independent tool execution
│   └── models.py          # SQLAlchemy data models
├── alembic/               # Committed database migration
├── data/                  # Original catalogue and evaluation intents
├── frontend/              # React/Vite application and parser tests
├── scripts/               # Evaluator, provider diagnostic and smoke clients
├── tests/                 # Backend unit and integration tests
├── evals/                 # Evaluation methodology and measured summaries
├── docs/API.md            # REST, chat and MCP reference
├── deploy/                # Runtime startup and deployment guide
├── ARCHITECTURE.md        # System design, safety and data flows
├── Dockerfile             # Multi-stage frontend/backend image
├── compose.yaml           # Local development database
├── compose.demo.yaml      # Isolated full-stack Docker deployment
└── render.yaml            # Render service configuration
```

## Limitations and responsible use

- Simulated orders only; no payment, real delivery, live inventory or real-world allergen guarantees.
- The dataset has incomplete meal coverage and static opening flags; calculated ETAs are estimates, not promises.
- Provider availability and quota may trigger deterministic fallback. The fallback is not a general-purpose language model.
- External MCP clients use fixed bearer authentication, not full OAuth discovery. They must independently obtain actual human approval before checkout.
- The public evaluation-token endpoint is intentionally available for testing. Production rate limiting, abuse controls, retention/privacy management, backups and operational hardening are not implemented.
- Use synthetic profiles, keep secrets and raw evaluation transcripts private, and confirm permission to redistribute the supplied challenge dataset before public distribution.
