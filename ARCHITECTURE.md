# Twiggy Genie — System Architecture

This document describes the application boundaries, agent execution model, authoritative commerce rules, persistence and deployment of Twiggy Genie. The system is a simulated food-ordering application, not a real payment or fulfillment system.

## Design goals

- Reuse one authoritative commerce layer across REST, MCP and the conversational interface.
- Separate probabilistic tool planning from deterministic validation and authorization.
- Ground dish selection, pricing, availability and delivery estimates in persisted catalogue data.
- Require explicit, expiring, user-scoped authorization for order placement.
- Preserve user isolation, observable tool execution and repeatable evaluation.

## System overview

```mermaid
flowchart TB
    Browser["React / TypeScript client"]
    Client["External MCP client"]
    Eval["Evaluation and smoke clients"]
    subgraph App["FastAPI application"]
        Auth["Bearer authentication"]
        Chat["Chat REST / SSE adapter"]
        Commerce["Commerce REST adapter"]
        MCP["MCP SDK Streamable HTTP"]
        Agent["Genie turn controller"]
        Policy["Intent / constraint policy"]
        Fallback["Deterministic catalogue fallback"]
        Planner["Groq provider adapter"]
        Dispatch["Typed tool dispatcher"]
        Services["Catalogue · Cart · Checkout · Orders"]
        Storage["Chat state and trace repository"]
        ORM["SQLAlchemy / psycopg"]
    end
    Groq["Groq model API"]
    DB[("PostgreSQL")]
    Browser --> Auth
    Client --> Auth
    Eval --> Auth
    Auth --> Chat
    Auth --> Commerce
    Auth --> MCP
    Chat --> Agent
    Agent --> Policy
    Agent --> Fallback
    Agent --> Planner
    Planner <-->|"Restricted tool plans"| Groq
    Agent --> Dispatch
    Fallback --> Dispatch
    MCP --> Dispatch
    Dispatch --> Services
    Commerce --> Services
    Agent --> Storage
    Storage --> ORM
    Services --> ORM
    Auth --> ORM
    ORM --> DB
```

### Component responsibilities

| Component | Repository location | Responsibility |
|---|---|---|
| Web application | `frontend/src/` | Authenticated workspace, profile, chat, rendered SSE events, cart, preview and order history. |
| HTTP API | `app/main.py`, `app/routers/` | Route composition, authentication, request validation, JSON/SSE transport and safe error responses. |
| Identity | `app/auth.py`, `app/auth_schemas.py`, `app/preferences.py` | Password hashing, token issuance and resolution, normalized profile constraints. |
| Agent controller | `app/agent/engine.py`, `policy.py` | Extract constraints, recognize intent/approval, bound planner operations, select fallback and render grounded responses. |
| Model adapter | `app/agent/llm.py` | Send restricted tool definitions and conversation context to the Groq SDK; collect token usage. |
| Chat persistence | `app/agent/storage.py` | Own sessions, turn leases, messages, redacted traces and encrypted private pending authorizations. |
| MCP transport | `app/mcp_server.py` | Official SDK stateless Streamable HTTP, per-request bearer verification, typed tool discovery and results. |
| Tool contracts | `app/tool_contracts.py`, `app/tool_dispatch.py` | Pydantic schemas, trusted principal identity, service invocation and output validation in a database transaction. |
| Commerce services | `app/services/` | Catalogue, ETA, diet/allergy/budget rules, cart validation, checkout and order simulation. |
| Persistence | `app/models.py`, `app/db.py`, `alembic/` | Relational entities, sessions, constraints and schema migration. |
| Catalogue and verification | `data/`, `app/dataset.py`, `app/seed_data.py`, `scripts/`, `tests/` | Original dataset ingestion/validation, test clients, independent scoring and regressions. |

## Agent execution and streaming

Authenticated chat requests resolve the user identity before claim of an owned chat session. The server holds a short row lock only while claiming the turn, saving the incoming message and consuming prior pending chat state. Concurrent turns in the same session are blocked; a stale lease can recover after ten minutes. External model work runs outside that claim transaction, and each tool invocation uses its own database transaction.

```mermaid
sequenceDiagram
    actor U as User
    participant W as Web client
    participant A as Genie controller
    participant P as Policy / planner
    participant T as Typed dispatcher
    participant S as Commerce services
    participant D as PostgreSQL
    U->>W: Request a meal and restrictions
    W->>A: Authenticated POST /stream
    A->>D: Claim owned session and persist input
    A->>P: Extract and merge constraints
    P-->>A: Discovery/edit plan or clarification
    loop Permitted operations
        A-->>W: tool_call event
        A->>T: Validated tool arguments + trusted user
        T->>S: Execute commerce operation
        S->>D: Read / validate / persist
        D-->>S: Authoritative records
        S-->>T: Typed result
        T-->>A: Result
        A-->>W: tool_result / cart event
    end
    A->>T: Request formal preview when appropriate
    T-->>A: Verified preview / private token
    A->>D: Persist encrypted pending approval and result
    A-->>W: Safe preview, verified text, done
    W-->>U: Show proposed order and request approval
```

The controller can select the local deterministic fallback or a Groq tool planner depending on intent, configuration and provider results. The external model receives nonprivileged tool definitions for `search_restaurants`, `get_menu`, `add_to_cart` and `view_cart`; browsing removes the editing tool. The controller checks the model's requested operation against its allowlist, parses strict typed arguments, binds explicit user constraints and checks candidate dish IDs. Direct named-item and certain cart/approval/management intents are handled locally.

The agent is bounded to 20 tool calls and four model rounds per turn. Provider exceptions result in a sanitized notice and fallback behavior where applicable. Conversation text, relevant profile and cart context may be sent to Groq; API credentials, pending checkout tokens and raw restaurant descriptions are excluded. Users must not put sensitive data in free-form messages.

SSE emits named events carrying JSON: `meta`, `tool_call`, `tool_result`, `cart`, `preview`, `order`, `notice`, `delta`, `done` and `error`. Tool events reflect actual execution. Verified final text is streamed in chunks after rendering, not as untrusted provider output. The JSON chat endpoint uses the same controller. On interruption the stream clears abandoned pending authorization; a committed mutation is not automatically replayed. Refresh the cart/order state before retrying.

## Commerce and authorization

### Constraint enforcement

The shared services combine the authenticated user's saved preferences with draft restrictions and valid request constraints. Diet can become stricter, excluded allergens are unioned, and explicit total/ETA caps use the tighter limit. The agent carries conversational diet/allergy restrictions across a cleared draft. Saved restrictions cannot be bypassed by a model or client-provided price.

- Search returns open, same-city restaurants with qualifying dishes, checking all requested dish conditions together.
- Menu results indicate eligibility; raw restaurant descriptions are not exposed.
- Cart mutations validate the complete proposed one-restaurant draft. Remove/reduce/restrict operations can repair invalidated drafts.
- Prices come from the catalogue. Explicit total caps are hard limits; a saved budget is a separate review threshold.
- ETA is preparation time plus rounded-up travel time based on Haversine distance, road-distance multiplier and configured speed. A cart uses maximum dish preparation time and shared restaurant travel time.
- The catalogue uses static `is_open` flags. Neither those flags nor synthetic allergen labels guarantee real-world availability or cross-contact safety.

### Confirmation state machine

A read-only cart preview never issues an authorization. Formal checkout validates the draft and returns either a spending review challenge or a final confirmation.

```mermaid
flowchart TD
    Draft["Validated draft"] --> Preview["Formal checkout preview"]
    Preview --> Valid{"Cart satisfies hard constraints?"}
    Valid -->|No| Repair["Blocked: correct draft"]
    Repair --> Draft
    Valid -->|Yes| Spend{"Above either saved budget or ₹2,000?"}
    Spend -->|Yes| Review["ADDITIONAL_APPROVAL_REQUIRED"]
    Spend -->|No| Confirm["CONFIRMATION_REQUIRED"]
    Review -->|Explicit spending approval| Confirm
    Review -->|Decline / expire / edit| Draft
    Confirm -->|Separate explicit final approval| Verify["Validate and consume final token"]
    Confirm -->|Decline / expire / edit| Draft
    Verify -->|Valid| Placed["Simulated order placed; cart cleared"]
    Verify -->|Invalid / stale| Draft
```

The review token has a different purpose from the final order token. Spending approval cannot override diet, allergens, explicit total, city, opening or ETA constraints. Preview includes an expiry (300 seconds by default); confirmation checks the owner, cart, cart/profile versions, purpose, fingerprint, expiry and single use. Database confirmation records store only SHA-256 digests.

For Genie, the pending raw token is encrypted using Fernet in the owning chat's private state. Only the controller's approval branch can unseal it after a recognized explicit approval from a later user turn. A mixed request such as “yes but no peanuts” is not a final approval. The client receives a safe preview and sends a separate user message; no raw checkout token appears in Genie previews or tool traces. Checkout is never delegated to the model.

The final checkout transaction locks user → cart → confirmation and share-locks catalogue rows for snapshot validation. Creating the immutable order and item snapshots, consuming the authorization and clearing the cart commit together. A token replay or stale snapshot is rejected. REST and external MCP clients receive the required server-issued ID and must independently obtain human approval: a bearer token alone cannot authenticate the human intent behind a request.

### Order lifecycle

```mermaid
stateDiagram-v2
    [*] --> PLACED
    PLACED --> ACCEPTED
    ACCEPTED --> PREPARING
    PREPARING --> OUT_FOR_DELIVERY
    OUT_FOR_DELIVERY --> DELIVERED
    PLACED --> CANCELLED
    ACCEPTED --> CANCELLED
    DELIVERED --> [*]
    CANCELLED --> [*]
```

Status is time-driven using the accelerated simulation clock, with a minimum total duration of 20 seconds. Tracking and cancellation are scoped to the authenticated order owner. Cancellation is permitted only while placed or accepted.

## Data architecture

The initial Alembic revision `285efdf90cf9` creates the application's relational schema. The catalogue seed uses original IDs and repeatable upserts. The following is a logical relationship diagram; see `app/models.py` and the migration for exact columns and constraints.

```mermaid
erDiagram
    USERS ||--o{ API_TOKENS : owns
    USERS ||--o| CARTS : owns
    CARTS ||--o{ CART_ITEMS : contains
    RESTAURANTS ||--o{ DISHES : offers
    DISHES ||--o{ CART_ITEMS : selected
    RESTAURANTS ||--o{ ORDERS : fulfills
    DISHES ||--o{ ORDER_ITEMS : referenced
    USERS ||--o{ ORDERS : places
    ORDERS ||--o{ ORDER_ITEMS : snapshots
    USERS ||--o{ ORDER_CONFIRMATIONS : authorizes
    CARTS ||--o{ ORDER_CONFIRMATIONS : binds
    USERS ||--o{ CHAT_SESSIONS : owns
    CHAT_SESSIONS ||--o{ CHAT_MESSAGES : contains
    CHAT_SESSIONS |o--o{ TOOL_CALL_LOGS : records
    USERS ||--o{ TOOL_CALL_LOGS : owns
```

| Data group | Tables | Purpose |
|---|---|---|
| Identity | `users`, `api_tokens` | Saved preferences, profile version, password hash and token digests. |
| Catalogue | `restaurants`, `dishes` | Original restaurant/dish IDs, eligibility attributes, prices, preparation time and location. |
| Draft | `carts`, `cart_items` | User-owned draft and versioned constraints, dish quantities. |
| Checkout and orders | `order_confirmations`, `orders`, `order_items` | Hashed review/confirmation authorization and immutable priced item snapshots, simulated status. |
| Conversation | `chat_sessions`, `chat_messages`, `tool_call_logs` | Session lease/state, conversation messages and redacted execution records. |

## Web client

The React/Vite UI is a single workspace for authentication, preferences, conversations, cart, confirmation and orders. Development uses a same-origin Vite API proxy. In the built deployment, FastAPI mounts only `frontend/dist` after API/MCP routes. The per-tab bearer credential is stored in sessionStorage; the client preserves the last chat for the user, never passwords or private checkout tokens.

The fetch-based SSE parser handles incremental UTF-8 content. The UI updates tool activity, cart and verified previews, restores message history, and guards confirmation controls against expired previews or changed cart/profile versions. Backend enforcement remains authoritative. Order status is polled every four seconds while visible rather than pushed through SSE.

## Deployment topology

```mermaid
flowchart LR
    Browser["Browser / evaluator"] -->|HTTPS| Render["Render Docker service"]
    MCP["External MCP client"] -->|"HTTPS + bearer"| Render
    Render -->|"TLS PostgreSQL"| Neon[("Dedicated Neon PostgreSQL")]
    Render -->|"Restricted tool planning"| Groq["Groq API"]
    Render --> Rules["Local rules fallback"]
```

A Node.js build stage runs frontend tests and compiles the UI. The Python runtime stage packages FastAPI, the built assets, migrations, catalogue and smoke clients, then runs as a non-root user. Startup validates the Fernet key, validates the dataset, applies the migration, seeds the database and starts one Uvicorn worker. Render terminates HTTPS, and Neon persists application state outside the container. A separate local full-stack Compose service uses its own named database volume.

The recorded public verification on 26 December 2026 corresponds to runtime commit `ca106be2ba611a8a33b673a27e4b0a4f5d08c5c9`; see the [deployment guide](deploy/README.md) and [measured hosted evaluation](evals/deployed_results.md). Concurrent multi-instance migration/seed startup is not managed by this deployment configuration.

## Trust boundaries and limitations

| Risk | Implemented control / remaining boundary |
|---|---|
| Unauthorized access | Opaque expiring bearer token resolved on every protected request; Argon2 passwords; owner-scoped server queries. |
| Model privilege escalation | Strict schemas, allowed discovery/edit tools, server-controlled confirmations and no client/model-supplied principal ID. |
| Prompt injection | Catalogue descriptions are treated as untrusted and withheld from tools; model instructions and deterministic validation add defenses but are not a universal security proof. |
| Forged, stale or replayed approvals | Purpose-bound, owner-bound, expiring, single-use confirmation; snapshot checks and atomic placement. |
| Secret exposure | Environment-based configuration, hashed bearer/confirmation records, encrypted chat approval state and redacted tool traces. Use a stable private Fernet key and HTTPS. |
| Shared origins | MCP host/origin protection; loopback and configured hosts accepted. Cross-origin browser MCP is not enabled by default. |
| Public abuse and privacy | Evaluation-token issuance is intentionally public. Production rate limits, OAuth discovery, abuse mitigation, retention and operational controls require additional work. |

The simulator has no payment integration, real fulfillment, production SLA, or real-world allergen guarantee. Evaluation scores measure only the supplied intents and implemented checks. See the [API reference](docs/API.md), [evaluation protocol](evals/README.md) and [deployment guide](deploy/README.md) for operational details.
