# Architecture

## Implemented through Phase 4

REST client → FastAPI authenticated routes → shared typed catalogue, cart,
checkout and order services → SQLAlchemy → PostgreSQL.

Upcoming: React + Vite UI → FastAPI chat REST/SSE → Genie agent → shared
typed tool dispatcher → the same commerce services. External MCP clients
→ /mcp (official SDK, Streamable HTTP, authenticated per user) → the same
dispatcher. No LLM or external tool may choose a user ID.

## Trust boundaries

- The authentication layer resolves opaque bearer credentials; all cart,
  confirmation and order operations are scoped to the verified principal.
- Catalogue descriptions are untrusted and omitted from structured outputs.
- Profiles and explicit draft restrictions constrain discovery and cart
  mutations; checkout repeats validation using authoritative prices and
  availability. Explicit total limits cannot be waived by a spending review.
- Read-only cart preview is distinct from formal checkout preview. The latter
  issues either a REVIEW challenge (above profile budget or ₹2,000), or an
  ORDER confirmation. A consumed REVIEW unlocks a separate ORDER confirmation
  for the same snapshot. Hashes, purpose, owner, versions, fingerprint,
  expiry and consumption are validated in the server, independent of prompts.
- The adapter commits a single transaction. Locks follow user → cart →
  confirmation; rows used in checkout are share-locked against catalogue
  changes. Placement consumes the final token, snapshots the order and
  clears the draft atomically. Concurrent replay cannot create two orders.
- Orders progress using the elapsed-time simulator; tracking and cancellation
  remain user-scoped.
- Future Genie chat must store pending review/confirmation state and accept
  separate explicit human approval turns before invoking the appropriate
  service. External MCP callers must honor the same human approval contract;
  bearer authentication cannot prove the identity of the person saying yes.

No new dependency or database migration is needed for Phase 4: the original
schema already contains the confirmation table and checkout fields.
