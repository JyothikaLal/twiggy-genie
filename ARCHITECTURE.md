# Architecture

## Implemented through Phase 9

```mermaid
flowchart LR
    REST[REST clients] --> Auth[Bearer authentication]
    MCP[External MCP clients] --> MCPAuth[MCP bearer verification]
    MCPAuth --> Transport[Official SDK Streamable HTTP]
    Transport --> Dispatcher[Typed tool dispatcher]
    Chat[Genie JSON or SSE chat] --> Auth
    Auth --> Agent[Server-controlled Genie turns]
    Agent --> Model[Groq tool planner / rules fallback]
    Model --> Agent
    Agent --> Dispatcher
    Auth --> Commerce[Shared commerce and checkout]
    Dispatcher --> Commerce
    Agent --> DB[(PostgreSQL)]
    Commerce --> DB
    UI[React / Vite Genie workspace] --> Chat
    UI --> REST
```

Phase 5 MCP route is unchanged. REST and MCP share authoritative commerce
services. Genie uses the shared typed dispatcher for every commerce tool call
rather than implementing independent pricing or order writes. Only a verified
principal supplies user identity; no client/LLM-provided user ID is accepted.

## Agent and chat

Authenticated /api/chat endpoints open short DB transactions. The controller
claims one turn per owned session with a row lock and stored lease, releases
that transaction before external model work, and persists user/assistant
messages and tool traces. A timed-out lease recovers after 10 minutes. Each
tool call owns a separate transaction. A stream emits tool events as tools
execute, verified final chunks and a done result. It never streams unverified
model-generated checkout assertions.

Groq receives only nonprivileged discovery and editing tool definitions;
server-enforced allowlist and Pydantic schemas reject arbitrary operations,
caller IDs and price overrides. Model failures fall back to a local catalogue
ordering algorithm with an explicit mode metric. Known constraints are extracted
from user text and persisted as tighter cart restrictions; stored profile
constraints remain authoritative (including after clearing a draft). Raw
restaurant descriptions are never returned by catalogue tools. The controller
does not trust model-provided yes, review IDs or confirmation IDs.

## Human confirmation state machine

The server issues a formal preview via the shared tool. ChatSession.state
stores only an encrypted pending raw token (Fernet) and safe status/total/expiry;
confirmation-table records contain hashes. The server consumes the pending chat
authorization at the start of a later user turn, and only a recognized explicit
approval utterance can use it. An additional spending review is separate from
the final yes. Model-generated operations cannot enter this branch. Profile,
cart and catalogue changes still invalidate the commerce confirmation.
A different chat has no access to the original pending state. No raw token is
included in model context, chat messages, tool logs, or SSE payloads.
Configure GENIE_STATE_KEY for stable production encryption; otherwise pending
previews expire effectively upon restart.

## Commerce and security

- Every search/cart/checkout operation uses database diet, allergy, city,
  authoritative prices, opening flag and ETA constraints.
- Explicit budget is a hard cap; saved budget and above-₹2,000 orders require
  separate spending approval.
- Confirmation hash, owner, purpose, versions, fingerprint, expiry and
  consumption are validated in code. Transactions lock user → cart →
  confirmation, with share-locked catalogue rows at checkout. Placement
  consumes the token, snapshots the order and clears the cart together.
- Order tracking and cancellation remain user-scoped.
- MCP uses stateless Streamable HTTP JSON responses with host/origin checks;
  every request resolves the bearer token via PostgreSQL.
- External fixed-bearer MCP clients must honor the same human approval
  contract; bearer auth alone cannot prove a human spoke. OAuth-only integrations,
  public HTTPS deployment and abuse prevention remain future work.

## React web application

The Vite dev/preview proxy forwards same-origin /api requests. In production
FastAPI optionally serves frontend/dist after all API/MCP routes, enabling one
HTTPS origin. The frontend stores only the bearer token in sessionStorage and
a per-user last chat identifier, not passwords, payment details or checkout
tokens. It validates the restored profile, uses owner-scoped REST endpoints
for cart/orders, and streams chat turns with fetch POST and an incremental
UTF-8/SSE parser. User actions and visible tools use the same agent backend;
the browser cannot create checkout authorization or submit model output as
user confirmation. Only an explicit separate approval message can trigger
placement, and the backend independently validates the token. The UI guards
stale cart/profile versions and expired previews and never automatically
retries a potentially committed turn. Order status is polled every four seconds
while visible (not an SSE push channel).

## Deployment configuration (Phase 9)

A multi-stage Docker build compiles React and serves its static output from FastAPI. One HTTPS origin serves the web UI, REST, SSE and /mcp. Render terminates TLS; an external PostgreSQL database stores persistent state. Startup validates configuration, migrates and seeds the unchanged catalogue before starting a single Uvicorn worker. The stable Fernet key is supplied as a secret. Deploy one instance against a dedicated database; concurrent migration/seed startup is not supported by this configuration. Public HTTPS verification and abuse prevention remain outstanding until verified.

<!-- PHASE9-FINAL-BEGIN -->
## Phase 9 — Verified deployment topology

```mermaid
flowchart LR
    U[Browser / evaluator] -->|HTTPS| R[Render Docker: FastAPI + built React]
    M[External MCP Inspector] -->|HTTPS / bearer| R
    R -->|TLS PostgreSQL| N[(Dedicated Neon PostgreSQL)]
    R -->|tool planning only| G[Groq API]
    R --> F[Deterministic fallback]
```

Render serves frontend assets and REST/SSE/MCP on one origin. Its container runs one Uvicorn worker as a non-root user and initializes the committed migration chain and original dataset before serving. Neon persists state outside the container; cloud credentials and the stable Fernet key remain secret. Local development and the isolated Docker test deployment are separate databases. Public test-account identity was cross-checked in the intended Neon database without publishing its ID. Inspector used Streamable HTTP with an opaque scoped-by-user bearer, not OAuth discovery. The system is a demonstration; limitations and measured fallback are listed in [SUBMISSION.md](SUBMISSION.md).
<!-- PHASE9-FINAL-END -->
