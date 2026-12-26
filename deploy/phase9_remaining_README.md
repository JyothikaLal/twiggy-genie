# Twiggy Genie: remaining Phase 9.4–9.6

This add-on contains **three new files only**. It does not overwrite your Dockerfile,
application, Compose config or existing .env. It assumes the previous Phase 9
Docker fixes and logging regression have been applied.

## Fast path (your current state)

Download the ZIP to ~/Downloads, then extract it from the repository root:

```bash
cd ~/projects/twiggy-genie
source .venv/bin/activate
unzip -n "$HOME/Downloads/twiggy-phase9-remaining.zip" -d .
python deploy/phase9_remaining.py --reuse-smoke-results
```

Use the actual archive filename if your browser renamed it. The -n option avoids
overwriting existing files; if already extracted from a different bundle version,
review the files before replacing them.

The flag reuses your supplied MCP, Genie and browser smoke results only if the
known code files and recorded Docker image ID prefix match. The script still
validates container health, migration, non-root operation, frontend and database
isolation; verifies that exact simulated order IDs survive container recreation;
and records safe provider classifications and a resource snapshot. It stops the
isolated Compose project afterward unless --keep-running is supplied. The named
volume is preserved. It never deletes your original development database.

It next updates README/deployment instructions and render.yaml, stages only the
listed files, and asks before committing and pushing to main. Review the staged
diff; it performs only lightweight secret checks, not a full secret scanner.

Finally it asks you to create a dedicated **free** Neon PostgreSQL 16 project in
Singapore at https://console.neon.tech/ (choose the existing default neondb
database or twiggy_genie). Click Connect, disable connection pooling and copy the
direct URL with SSL parameters. Paste it only at the hidden terminal prompt.
The script creates .env.phase9-cloud mode 600 with a separate Fernet key if
absent; it preserves that file/key on re-runs. It verifies SSL, initializes the
database from the committed migrations and original catalogue, checks counts
and generates an updated committed-source ZIP in ~/Downloads.

Do not share the real URL, API key, real .env, .env.phase9-cloud or Fernet key.
Cloud setup and GitHub authorization may require manual action. No Render
service is created by this bundle. The free plan is only for a demonstration.

## If execution stops

The script exits nonzero on a failed check, does not force push, and does not
continue to the next stage. Resume from the failed stage:

```bash
python deploy/phase9_remaining.py --stage local --reuse-smoke-results
python deploy/phase9_remaining.py --stage checkpoint
python deploy/phase9_remaining.py --stage neon
```

If the source or image differs from your supplied successful smoke snapshot, or
there are no test orders, run the local stage **without** the reuse flag:
```bash
python deploy/phase9_remaining.py --stage local
```
This rebuilds the image using Docker's cache and runs the Groq, MCP, Genie and
Playwright diagnostics again.

Pass --keep-running to leave the isolated Docker project started after local
verification. To start it later use the existing Compose configuration.

Phase 9.4 and 9.6 concise verification records are in the git metadata directory
(`.git/phase9-local.json`, `.git/phase9-neon.json` for a normal clone), and
progress is printed in the terminal. The records have no API keys or URLs with
credentials and are not committed. You can share the terminal summaries after
redacting sensitive data. The database's order IDs are compared internally,
not included in the report.

The script requires the existing project virtualenv, Docker Compose, Git login
and Playwright for full rechecks. It was syntax- and mock-tested in the review
environment; actual Docker, GitHub, and Neon execution must happen on your PC.

## Remaining after 9.6
Render deployment, HTTPS public smoke tests, external MCP Inspector with a fresh
fixed-bearer token, gated remote 40-intent evaluation and final documentation.
