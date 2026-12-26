# Twiggy Genie — Final submission

## Public demonstration

**Status:** Public demo deployment verified. All orders are simulated.
- Frontend: https://twiggy-genie-qbtm.onrender.com
- API documentation: https://twiggy-genie-qbtm.onrender.com/docs
- Health: https://twiggy-genie-qbtm.onrender.com/api/health
- MCP: https://twiggy-genie-qbtm.onrender.com/mcp (Streamable HTTP, fixed bearer)
- Source: https://github.com/JyothikaLal/twiggy-genie
- Runtime tested commit: `ca106be2ba611a8a33b673a27e4b0a4f5d08c5c9`
- Verification date (UTC): 2026-12-26T14:50:35+00:00

## What the system implements

Authenticated user profiles, six-city catalogue, constrained restaurant discovery and menus, cart management, confirmation and separate large-spend approval, simulated order lifecycle, typed eight-tool MCP server, Groq tool planner with deterministic fallback, authenticated SSE and React/Vite chat workspace. The supplied catalogue and 40 evaluation intents have not been changed for the benchmark.

## Demonstration walkthrough

1. Open the public app and choose a fresh demo account.
2. Ask: **order something spicy under 300 that arrives in 30 minutes, no peanuts, I am vegetarian**.
3. Inspect the tool trace and verified cart preview; no order should exist before human approval. Explicitly confirm only a simulated order.
4. In a separate fresh chat/cart, ask for D2114, then make it two; inspect the updated total. Request eight portions only on a suitable test profile, observe the separate spending approval, then decline the final order if appropriate.
5. For MCP, use a fresh synthetic evaluation bearer created via POST /api/eval/token (diet=veg, allergens=[peanut], city=Bengaluru, budget=500). Connect an external fixed-bearer Streamable HTTP client to the /mcp endpoint. Never put tokens in screenshots or source. Test discovery, search, cart preview and invalid confirmation; never place a real order.
6. Inspect [the detailed evaluation](evals/deployed_results.md).

## Verification checklist and measured results

| Phase | Evidence |
|---|---|
| 9.3 local | 115 backend tests, 68 subtests, 6 frontend tests, seven browser scenarios (previous user-run results) |
| 9.4 Docker | Non-root, healthy and isolated database; 3 order IDs before and 3 after recreation |
| 9.5 GitHub | Deployment checkpoint pushed |
| 9.6 Neon | TLS, 13 tables, migration 285efdf90cf9; 120 restaurants, 3,000 dishes at initialization |
| 9.7 Render | Dashboard commit/logs operator confirmed; health independently verified |
| 9.8 Public | HTTPS, frontend/assets, OpenAPI, auth, private-path checks, exact fresh account in intended Neon, isolated cart, SSE and browser smoke |
| 9.9 MCP | Official SDK and Inspector CLI 2.20.0, 8 tools, schemas, invalid confirmation denied |
| 9.10 Deployed | 35/40 (87.5%); 0 detected violations; 0 execution errors |
| 9.11 Documentation | Generated from verification records; raw credentials and transcripts excluded |

Actual modes: groq, groq_fallback, rules. Models: openai/gpt-oss-120b. Provider-failed turns: 27. Average case latency: 1997.7 ms; estimated model cost USD: Unknown. Cost excludes hosting and database. Detected zero violations, when observed, is not a general safety proof.

## Known limitations / review

- Free demo hosting can sleep and provider quotas may trigger rules fallback; no production SLA.
- Catalogue meal matching is incomplete for some requests. The existing test scorer checks specific structured requirements but not all relevance or adversarial inputs. No benchmark data was altered.
- No payment, real purchase, live restaurant fulfillment or production abuse controls. Use synthetic profiles only.
- MCP uses fixed bearer authorization (not full MCP OAuth discovery). Public evaluation token issuance is intentionally exposed for demonstration; rate limits, retention/privacy controls and operational hardening are future production work.
- Evaluation finding status: No detected constraint violations or execution errors in this run; task and provider limitations remain.
- Never commit or publish Neon/Groq credentials, Fernet keys, raw session/confirmation IDs or user data.

## Reproducibility

See [README](README.md), [architecture](ARCHITECTURE.md), [deployment](deploy/README.md) and [automation runbook](deploy/phase9_final_README.md). Runtime code is unchanged from the tested commit; final documentation may be a later Git commit.
