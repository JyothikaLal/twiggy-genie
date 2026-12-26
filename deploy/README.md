# Deployment and Operations

The application can run locally as a single-origin Docker stack or on Render with an external PostgreSQL database. Deployment is intended for a simulated public demo, not a production commerce service.

## Local container deployment

Use Docker Compose v2 and an existing `.env` configured from `.env.example`. Generate a stable Fernet key as described in the [project setup](../README.md); container startup requires it.

```bash
docker compose -p twiggy-demo -f compose.demo.yaml build web
docker compose -p twiggy-demo -f compose.demo.yaml up -d --no-build --wait
curl -fsS http://127.0.0.1:8001/api/health
```

Open http://127.0.0.1:8001. The full stack uses an isolated database and named volume rather than the database in `compose.yaml`. Configure `GENIE_MODE` and `GROQ_MODEL` in `.env` as desired; rules mode does not require an API key.

To verify persistence, record synthetic order IDs through the normal API, recreate the web container without removing volumes, and check the same account's orders.

```bash
docker compose -p twiggy-demo -f compose.demo.yaml up -d --force-recreate --wait web
docker compose -p twiggy-demo -f compose.demo.yaml logs --tail=60 web
```

Stop the stack with `docker compose -p twiggy-demo -f compose.demo.yaml down` without `-v` to retain its database. If a previous stack occupies port 8001, stop it without deleting its volume. Named volumes from other Compose projects are not automatically migrated to this stack.

The Dockerfile builds and tests the frontend, verifies the native esbuild dependency, packages runtime files and launches Python as a non-root user. `deploy/start.sh` validates the environment and dataset, applies Alembic migrations, seeds the catalogue and starts one Uvicorn worker.

## Public HTTPS deployment

Use a dedicated PostgreSQL database (for example, Neon) and a Render Docker web service. The included `render.yaml` defines the service in Singapore with the root Dockerfile and `/api/health` health check. Free-plan availability, resource limits and billing are provider-dependent; idle services may sleep.

### Database and secret configuration

Create or reuse the dedicated demo database. Use its PostgreSQL connection URL with SSL parameters. Never reuse a local development database or publish connection credentials. Use the existing stable cloud Fernet key when updating a deployed service; create a new key only for a genuinely new environment. Changing that key invalidates pending approvals, not placed orders.

Configure secrets in the Render dashboard rather than committing them:

| Setting | Value |
|---|---|
| `DATABASE_URL` | Dedicated cloud PostgreSQL URL with SSL parameters |
| `GENIE_STATE_KEY` | Stable environment-specific Fernet key |
| `GROQ_API_KEY` | Optional provider credential for hybrid planning |
| `GROQ_MODEL` | Available tool-calling model (default example: `openai/gpt-oss-120b`) |
| `GENIE_MODE` | `auto` or `rules` |

Use Render's Blueprint from the Git repository or configure a Docker web service manually using the root Dockerfile. Render supplies the port and external hostname. Keep one application instance: this configuration does not orchestrate concurrent migration and seed startup. For a custom MCP hostname/origin, set `MCP_ALLOWED_HOSTS` and `MCP_ALLOWED_ORIGINS` as described in the [API reference](../docs/API.md).

### Verify the service

Wait until migration, seed and application startup complete. Inspect the health response for 120 restaurants, 3,000 dishes and 111 open restaurants. Open the root URL and the OpenAPI documentation.

From a local virtual environment with dependencies installed:

```bash
BASE=https://twiggy-genie-qbtm.onrender.com
# Replace BASE if deploying a different service.
curl -fsS "$BASE/api/health"
python -m scripts.mcp_smoke --base-url "$BASE"
python -m scripts.genie_smoke --base-url "$BASE"
```

The smoke clients create synthetic accounts. The `--place-test-order` option explicitly approves a simulated order; use it only when intended. To test the real browser, install Playwright and Chromium locally, then run `python -m scripts.web_smoke --base-url "$BASE"`. Browser smoke includes simulated order creation. Do not replay interrupted or potentially committed requests automatically.

External MCP clients use Streamable HTTP at `$BASE/mcp` with a fresh evaluation bearer token, as documented in the [API reference](../docs/API.md). Verify tool discovery, catalogue results, preview and invalid confirmation rejection. Never call placement without human approval.

### Intent evaluation

Prefer an isolated local or test deployment. For an authorized remote test environment, the evaluation runner requires explicit remote opt-in:

```bash
python -m scripts.evaluate --base-url "$BASE" --allow-remote \
  --limit 40 --confirm-orders --output evals/runs/remote.json
```

This creates fresh synthetic accounts and may place simulated orders after verified previews. It is not a load test. Store raw transcripts privately and publish only reviewed, sanitized aggregate results. Exit code 1 indicates at least one failed intent, with reports still generated. See the [evaluation protocol](../evals/README.md).

## Recorded public deployment

| Item | Recorded evidence |
|---|---|
| Public origin | https://twiggy-genie-qbtm.onrender.com |
| Runtime commit | `ca106be2ba611a8a33b673a27e4b0a4f5d08c5c9` (operator-confirmed Render dashboard) |
| Deployment verification | 2026-12-26T14:41:02+00:00 UTC |
| Hosting | Render Docker, Singapore; dedicated Neon PostgreSQL 16, TLS and migration `285efdf90cf9` |
| Health | 120 restaurants, 3,000 dishes, 111 open restaurants |
| HTTP verification | HTTPS, frontend assets, API docs, auth/cart isolation, SSE, browser scenarios |
| MCP verification | Official SDK and Inspector CLI 2.20.0, eight tools, schema/discovery/preview, invalid confirmation rejection |
| Automated evaluation | 35/40 successful; zero detected violations and execution errors; 27 provider-failed turns |

The historical evidence refers to the runtime commit shown, not future redeployments. The local Docker verification also recorded matching simulated order IDs across container recreation. See the [measured evaluation](../evals/deployed_results.md) for task failures and limitations.

## Troubleshooting and maintenance

- If the catalogue health endpoint returns 503, check database connectivity, SSL settings, migration and seed logs without exposing secrets.
- If the UI is absent on the backend origin, build the frontend before starting FastAPI, or inspect the Docker frontend build.
- If the provider fails or quota is exhausted, inspect sanitized diagnostics using `python -m scripts.groq_check` in the configured environment (one small synthetic provider request; charges may apply), or explicitly use rules mode.
- If a pending approval expires or becomes invalid after a restart, ask for a fresh preview; never fabricate or reuse old tokens.
- Retain database volumes and secrets during upgrades. Review schema changes before applying them.

Public evaluation account issuance is intentionally enabled. Rate limiting, abuse prevention, managed backups, retention/privacy policies and full MCP OAuth are not supplied by this demo. Keep credentials, raw transcripts and user data out of the repository.
