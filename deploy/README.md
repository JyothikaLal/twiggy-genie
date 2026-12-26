# Phase 9 deployment

Use a dedicated Neon PostgreSQL database and a Render Docker web service (one instance). The free plan is a proposed demo configuration; availability, limits and pricing must be checked in the provider dashboard. Free services may sleep. A public demo has been verified; see the final deployment evidence below.

1. Create a Neon database and copy its direct PostgreSQL connection URL including SSL parameters. Do not use the local database or commit credentials.
2. Reuse the stable existing cloud Fernet key in the ignored .env.phase9-cloud; generate a new one only for a genuinely new deployment.
3. Push the patch to GitHub. In Render create a Blueprint from the repository and supply DATABASE_URL, GENIE_STATE_KEY and GROQ_API_KEY as secrets. Alternatively create a Docker web service using the root Dockerfile and /api/health health check. Set GENIE_MODE=auto and a model verified by scripts.groq_check. For rules-only testing use GENIE_MODE=rules. Render's external hostname is automatically accepted by the existing MCP implementation. For a custom domain set MCP_ALLOWED_HOSTS to its hostname and MCP_ALLOWED_ORIGINS to its HTTPS origin if needed.
4. Wait for migration, seed and startup logs. Check /api/health returns 120 restaurants and 3000 dishes. Open the root URL and test login, streaming and cart. Do not publish real user data.
5. From the local repository with dependencies installed, set BASE to the deployed HTTPS origin and run:

```sh
curl -fsS "$BASE/api/health"
python -m scripts.mcp_smoke --base-url "$BASE"
python -m scripts.genie_smoke --base-url "$BASE" --place-test-order
python -m scripts.web_smoke --base-url "$BASE"
```

Browser smoke requires playwright and Chromium. All smoke orders are simulated. The public /api/eval/token contract must remain accessible; avoid repeated load tests on the public service. Rate limiting, abuse prevention, backups and production privacy policies are not implemented by this demo patch.

For external MCP clients, obtain a fresh token using POST /api/eval/token with JSON {"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":300}. Configure Streamable HTTP URL BASE/mcp and Authorization: Bearer TOKEN. Never commit the token. Use MCP Inspector with custom headers or another compatible fixed-bearer client; OAuth-only clients are not supported. Verify tools/list, search, preview and invalid confirmation rejection. Never call place_order without explicit human confirmation.

Record actual public URL, deployment date, remote smoke outcomes and remaining limitations in README after verification. Do not claim deployment before it succeeds.

## Production-style local Docker verification

Use a configured local .env from the project root:

```sh
docker compose -p twiggy-phase9 -f compose.phase9.yaml build web
docker compose -p twiggy-phase9 -f compose.phase9.yaml up -d --no-build --wait
```

Open http://127.0.0.1:8001. The separate Compose database and named volume
preserve the original development database. Run MCP, Genie and browser
smokes against port 8001. Recreate containers without -v to verify persistence.
The Docker build verifies esbuild explicitly and makes packaged runtime files
readable to the non-root twiggy user.

The planned cloud region is Singapore for Render and Neon. Use dedicated
cloud database credentials and a stable, distinct cloud Fernet key.
See deploy/phase9_remaining_README.md for the automated verification runbook.

<!-- PHASE9-FINAL-BEGIN -->
## Final public deployment evidence

https://twiggy-genie-qbtm.onrender.com — deployed commit `ca106be2ba611a8a33b673a27e4b0a4f5d08c5c9`. Use [the final automation runbook](phase9_final_README.md) and actual [evaluation results](../evals/deployed_results.md). The Render configuration is root render.yaml, Docker, Singapore, /api/health with a dedicated Neon database. Do not share environment values. If a free service wakes slowly, wait for verified health; never automatically retry mutations. The local Inspector CLI exercised the actual HTTPS endpoint; no valid confirm token was used by Inspector itself.
<!-- PHASE9-FINAL-END -->
