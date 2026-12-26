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

Copy `.env.example` for the complete template.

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

The uploaded repository documents a prior seeded-database regression of 115 backend tests and 68 subtests, six frontend tests and seven browser scenarios. It also records local Docker persistence (three matching simulated order IDs before/after container recreation) and public HTTPS verification of authentication, cart isolation, SSE, browser flows, and the official MCP SDK/Inspector CLI with eight tools and rejection of invalid confirmations. These checks refer to previously tested builds, not a fresh test of later documentation changes.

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
