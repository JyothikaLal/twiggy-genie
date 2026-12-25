# Architecture (target; not yet implemented)
React + Vite UI -> FastAPI chat REST/SSE -> Genie agent -> shared typed tool dispatcher -> commerce services -> PostgreSQL.
External MCP clients -> /mcp (official SDK, Streamable HTTP, authenticated per-user) -> same typed dispatcher.

The database is shared; no LLM or external tool may choose a user ID.
Restaurant descriptions are retained in storage as untrusted catalogue data and must be excluded from agent-facing structured results.
Profiles apply immutable-for-tool-call dietary and allergy constraints. Explicit request constraints tighten cart restrictions.
Confirmation challenges and final order tokens must be separate, bound to owner/cart/profile versions and contents, expire, and be consumed atomically.
