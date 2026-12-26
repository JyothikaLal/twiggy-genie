# Twiggy Genie — Phase 9.7–9.11 automation

This add-on is designed for your repository after Phase 9.6. It does not replace
the application, dataset, Dockerfile, migrations, evaluator or Render Blueprint.
The manifest identifies the 83 runtime/regression files from the supplied
ca106be2ba611a8a33b673a27e4b0a4f5d08c5c9 archive. The runner stops on unexpected
runtime changes, private tracked files, or unsynchronized deployment commits.

## Start once

Download the ZIP, then run from the existing local clone (not a fresh download
without the earlier private verification records):

```bash
cd ~/projects/twiggy-genie
source .venv/bin/activate
unzip -n "$HOME/Downloads/twiggy-phase9-final.zip" -d .
python deploy/phase9_final.py
```

Use the actual archive filename if renamed by the browser. Do not overwrite
other files. The script pauses for manual Render account setup, confirmation
of harmless simulator test orders, evaluation usage, and Git review. It does
not sign in to a provider, upload secrets on your behalf, or select a paid plan.
Do not expose real user data. All orders are simulated. External provider
usage, hosting and npm downloads can have quotas or costs; verify your plan.

## 9.7 — Render cloud deployment (only required dashboard work)

The script checks your previous private .git/phase9-local.json and
.git/phase9-neon.json records and the pushed main branch. It creates
**.env.phase9-render** (mode 600, ignored by Git and Docker), containing only
the required cloud values from .env.phase9-cloud and the Groq key from .env.
It does not change .env or regenerate GENIE_STATE_KEY. If both optional price
variables were set in your local .env, the file includes those too.

1. Open https://dashboard.render.com/ and sign in with GitHub. Connect the
   JyothikaLal/twiggy-genie repository if asked.
2. Choose New -> Blueprint, select the repo, branch main, and root render.yaml.
   One Docker Web Service should be planned. Check that the plan is **Free**.
   Do not provision another PostgreSQL database. The existing Neon database is
   already initialized.
3. If Blueprint is unavailable, choose New -> Web Service -> Git repository.
   Select main, Docker runtime, root directory blank, Dockerfile ./Dockerfile,
   Singapore region, Free instance, and health check /api/health.
4. In the Blueprint required environment inputs or Environment settings,
   copy the values (not the key names) from the local **.env.phase9-render** file.
   Open it using your usual editor in a separate terminal (for example,
   `code .env.phase9-render` if VS Code's command is installed).
   Only copy the individual values into the official Render dashboard, or use
   Add from .env if available in the web service form. Never upload/share that
   file elsewhere or display its contents in a screenshot.

   | Environment key | Value source |
   |---|---|
   | DATABASE_URL | existing direct Neon URL, with SSL parameters |
   | GENIE_STATE_KEY | existing stable cloud Fernet key |
   | GROQ_API_KEY | previously verified local Groq key |
   | GROQ_MODEL | openai/gpt-oss-120b |
   | GENIE_MODE | auto |
   | GENIE_INPUT_USD_PER_MTOK / GENIE_OUTPUT_USD_PER_MTOK | optional actual configured rates only; add both or neither |

   The first three are sync:false in render.yaml and must be supplied by you.
   Render sets PORT and RENDER_EXTERNAL_HOSTNAME itself. No additional frontend
   hosting or Docker Compose configuration is required.
5. Apply or deploy after reviewing the Free configuration. Wait for the first
   build and start. Logs should show dataset validation, Alembic upgrade,
   repeatable seeding, and Uvicorn running. Do not share raw provider logs.
6. In the successful deployment's Events/Deploy details, copy the commit SHA
   (at least 7 matching hexadecimal characters) and the onrender.com HTTPS
   origin from the service dashboard. The script prompts for both. DO NOT
   guess the URL, use the dashboard URL, or paste any credentials.
7. Answer y when the script asks whether the deployment is Live and logs are
   reviewed. It checks the commit you report matches pushed HEAD, waits for
   exact public health counts, and records the result. The dashboard's commit,
   policy and region are operator-confirmed, not read through the Render API.

Render free instances may sleep, and the first build or cold start may take
minutes. GET-only readiness polling does not retry any mutations. If a deploy
fails, inspect Render logs and resume stage deploy when ready. Keep your
preexisting cloud Fernet key stable on future deploys.

If you prefer preparing the secret file before running the main script:

```bash
python deploy/phase9_final.py --stage prepare
```

## 9.8 — Public application verification

After you supply the real HTTPS URL, the script checks /health, /api/health,
frontend HTML + built Vite JS/CSS, OpenAPI paths, unauthenticated 401s, blocked
private-file paths, and two fresh synthetic accounts with isolated carts. It
checks a fresh public API user and its SHA-256 token hash in the intended Neon
database through a read-only SQL query (and verifies the migration and client
TLS), without printing or storing credentials/IDs in public evidence.

It then executes the existing Genie SSE and real Chromium smoke scripts with
your consent for simulated confirmations. The browser smoke checks seven
scenarios, including auth, cart, additional spending review, refresh, logout,
and responsive navigation. Existing successful component records are reused
on resume. In case of browser dependencies missing, run:

```bash
python -m pip install playwright
python -m playwright install chromium
```

Only if your browser requires system libraries, use Playwright's documented
OS dependency installation or use --chromium /path/to/chromium.
Existing local browser verification suggests you already have Playwright.

## 9.9 — External MCP Inspector

The existing official MCP Python SDK smoke performs transport, schemas,
allergen guard, simulated order, tracking, cancellation and replay checks.
It is not confused with the separate external Inspector check.

The runner additionally invokes the actual official
@modelcontextprotocol/inspector@2.20.0 CLI. It uses the legacy protocol era,
Streamable HTTP and a fresh fixed bearer token in a temporary mode-600 JSON
config, never in argv or public logs. It tests all eight tool names, input/output
schemas, search, menu, cart, preview, invalid confirmation rejection and no
premature order. The Inspector account never places an order. The token is
revoked through logout when possible; the temporary config is removed. If the
process is forcibly killed, a temporary directory may remain until OS cleanup;
delete the specific twiggy-inspector-* directory after the process exits.

The pinned Inspector requires Node 22.23.4+, 24.22.1+, or 26.12.1+.
The script uses a compatible native Node/npx when available, otherwise it runs
npx in a temporary node:24-bookworm-slim Docker container with an isolated
home/npm cache. No local project npm dependencies or application files are
changed. Initial package downloads can take time and require npm access.
Force a runtime with --inspector-runtime native or docker. See the official
Inspector reference https://github.com/modelcontextprotocol/inspector and
https://modelcontextprotocol.io/docs/tools/inspector.

Optional screenshot walkthrough (not needed for automated verification):
launch the same official Inspector Web UI locally using
`npx --yes @modelcontextprotocol/inspector@2.20.0` on a compatible Node
version. Leave its local session protection enabled. Add a Streamable HTTP
server at the actual BASE/mcp, custom Authorization header Bearer TOKEN,
protocol legacy. Obtain a separate fresh synthetic token from POST
BASE/api/eval/token with {"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}
using your local terminal (not chat); copy only the returned token into the
local Inspector. Connect, list tools, run search_restaurants with
{"restaurant_id":"R085","max_total":300,"max_eta_minutes":30,"min_spice_level":4}.
If showing preview, add D2114 first; never call place_order with the valid
confirmation ID unless intentionally placing a simulated order. Hide all
tokens, headers and confirmation IDs in screenshots. Delete the saved local
Inspector entry or revoke the token through /api/auth/logout afterward.
No screenshot is fabricated by this bundle; the automated evidence is real CLI
output validation rather than a visual GUI recording.

## 9.10 — Deployed automated evaluation

The existing scripts/evaluate.py scoring is imported unchanged; every one of
the 40 supplied intents counts, including failures or execution errors. The
same confirmed-order policy is used and fresh accounts are created by the
original run_case implementation. It sends explicit synthetic approvals only
after verified initial previews. The script asks permission before starting.
It runs sequentially with a short pause (no load test, no parallel calls).
Provider quota and latency may cause failures or fallback. A full evaluation
may take several minutes; do not rerun solely to chase a better score.

Private progress is saved after each complete case under Git metadata.
A stopped run resumes from the next case, not from intent 1. In-flight
interrupted cases may have created a synthetic account; no existing session
is replayed. Completed execution-error cases remain in the denominator.
Use --stage evaluate --repeat only if you explicitly want a new entire run
(old evidence is preserved privately). Network errors are counted, not masked.
The final published report contains only aggregate metrics and failed intent
IDs/reason codes, not raw chat, tokens, account IDs or confirmation IDs.
The local baseline 35/40 (87.5%) is not a promise of a deployed score.
Unknown estimated costs remain unknown. Any safety or execution finding marks
the final documentation REVIEW REQUIRED; it does not get called a healthy
benchmark. Task failures and provider-failed turns are always reported.

## 9.11 — Final documentation / GitHub / submission

After the required checks and full measurement, the script generates:

- README.md final public endpoints and evidence
- ARCHITECTURE.md verified deployment diagram and boundary notes
- deploy/README.md final operational instructions
- evals/README.md deployed evaluation protocol update
- evals/deployed_results.md measured comparison and failed IDs/reasons
- evals/deployed_summary.json sanitized machine-readable metrics
- SUBMISSION.md demonstration, links, evidence and known limitations

It stages only those 7 files and the four bundle source files. It checks Git
whitespace, known secret values, selected credential patterns and ignores.
Review before approving commit and push. It never force-pushes or deletes
database data. If the evaluation has safety/execution findings it explicitly
asks whether to publish a review-required report, not a readiness claim.
After the push it verifies HEAD==origin/main, clean status, source integrity
and creates ~/Downloads/twiggy-genie-phase9-final.zip (unique suffix if already
exists) from the committed Git tree. The archive is checked for required files,
known private credentials and raw evaluation JSON; this is not a comprehensive
secret scanner. Raw evidence stays in .git/phase9-final/ and is not committed.
The Docker application runtime was already deployed from the 9.6 commit; the
final documentation/automation commit may trigger a Render rebuild with the
same runtime source. The evidence records the actual dashboard-checked runtime
commit, not a fictitious new deployment. Check Render Events if a new build
runs after the final push.

## Resume / troubleshooting

```bash
python deploy/phase9_final.py --stage status
python deploy/phase9_final.py --stage deploy
python deploy/phase9_final.py --stage public
python deploy/phase9_final.py --stage inspector
python deploy/phase9_final.py --stage evaluate
python deploy/phase9_final.py --stage finalize
```

The normal main command also skips completed compatible stages. If service
health takes longer, use --stage deploy --wait-seconds 1200. Use --stage deploy
--redeploy only for a deliberately new deployment; it archives incompatible
stage records and makes you reverify downstream. --repeat on a selected stage
invalidates its dependent verification records and explicitly reruns using
fresh synthetic data. A declined final push preserves your local commit and
can be resumed with --stage finalize. If a Git change is unexpected, preserve it
and inspect rather than discard. If a smoke fails, inspect the indicated
private failure log; share only redacted excerpts. For Inspector errors, the
runner deliberately does not print raw CLI stdout/stderr or Authorization
headers. Check Node/version, npm connectivity, Render logs and the API health;
resume the Inspector stage. The SDK result is recorded separately to avoid
placing another test order on a normal Inspector resume.

If the Render/Groq/Neon environment changes after verifying, reverify the
deployment and its downstream evidence. Do not reuse prior evidence for a new
app release. Do not run concurrent copies of the runner in one clone.

Offline bundle unit tests (no public network or database calls):
```bash
python -m unittest discover -s deploy -p test_phase9_final.py -v
```

The bundle was reviewed against the supplied source, syntax-checked and
offline-tested. Actual Render/Neon requests, Chromium live checks, Inspector
npm package execution, the full remote benchmark and final GitHub push must
be confirmed on your own PC/dashboard. No live results are supplied inside
the initial patch.

Official references:
- https://render.com/docs/infrastructure-as-code
- https://render.com/docs/configure-environment-variables
- https://render.com/docs/free
- https://render.com/docs/health-checks
- https://modelcontextprotocol.io/docs/tools/inspector
- https://github.com/modelcontextprotocol/inspector/blob/main/clients/cli/README.md
