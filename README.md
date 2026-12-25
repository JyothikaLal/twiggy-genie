# Twiggy Genie — Phases 0–2

This is a development starter, **not a finished competition submission**. It includes the exact supplied catalogue and intents, initial SQLAlchemy model declarations, Alembic configuration, a validated PostgreSQL seed script, database checks and a Vite health-check frontend, and authenticated account/profile APIs.

## Start locally (Linux, from the project root)

Prerequisites: Python 3.12, Node.js 20.19+ (or a compatible newer LTS), Docker and Docker Compose. A fresh dedicated PostgreSQL database can be substituted for Docker by changing DATABASE_URL in .env.

```bash
cp .env.example .env
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements.txt
docker compose up -d --wait
python -m app.dataset
python -m unittest tests.test_dataset -v
```

Create the initial migration **once**, against an empty dedicated database. Review and commit the generated migration before adding new features.

```bash
alembic revision --autogenerate -m "initial schema"
alembic upgrade head
alembic check
python -m app.seed_data
python -m app.seed_data
pytest -q
```

On subsequent setup runs the repository should already contain that committed migration: run `alembic upgrade head` rather than creating another initial revision.

```bash
uvicorn app.main:app --reload --port 8000
```

From a second terminal in the project root:

```bash
curl http://127.0.0.1:8000/api/health
cd frontend
npm install
npm run build
npm run dev
```

Expect 120 restaurants, 3000 dishes, and 111 open restaurants. Vite is normally at http://localhost:5173. Backend docs: http://127.0.0.1:8000/docs.

## Next phases

Authentication and user profiles are implemented in Phase 2. Commerce, checkout guardrails, authenticated MCP, Genie agent, full UI, evaluations and deployment are upcoming phases. Add them only after verifying the foundation. Do not deploy or present this starter as production-ready.

Keep .env and tokens out of Git. The database credentials in compose.yaml are for a localhost development container only. Verify competition permission to put the supplied raw dataset in a public repository before pushing.

## Phase 2 — Authentication and profiles

Use the same database and initial migration; no new migration is needed. Tokens
are opaque bearer credentials stored only as SHA-256 digests, expire in 24 hours
by default (AUTH_TOKEN_TTL_SECONDS), and are revoked individually at logout.
Passwords are Argon2 hashes. Do not share tokens or .env.

| Method | Endpoint | Auth |
|---|---|---|
| POST | /api/auth/signup | Public |
| POST | /api/auth/login | Public |
| POST | /api/auth/logout | Bearer |
| GET | /api/profile | Bearer |
| PATCH | /api/profile | Bearer |
| POST | /api/eval/token | Public (required by evaluator) |

Example evaluator profile:
`{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}`.

Every successful evaluator-token request creates a fresh user and empty cart,
and returns exactly `{"token":"..."}`. Pass this token in the
`Authorization: Bearer TOKEN` header. This is the same identity resolver that
the forthcoming MCP server will use.

Signup requires an email, password and delivery address, plus city. Diet,
allergens and budget have safe defaults. Coordinates are optional as a pair;
if absent, the catalogue's city-centre approximation is used. Changing the city
or address without coordinates resets the approximation. If the city changes
without an address, the old address is replaced with a city-centre label.

Profile edits increment profile_version when data actually changes. Commerce
must revalidate the pending cart and bind checkout confirmations to this version.
The REST profile route is not an AI-callable profile modification tool.
Public evaluation accounts cannot log in with a password. The required public
evaluation endpoint is appropriate for the competition simulator; rate limits
and an abuse policy are still needed for a real production service.

Verify locally after applying Phase 2:
```bash
alembic check
python -m unittest tests.test_auth_schemas -v
pytest -q
```
Run integration tests against the dedicated local development database only.
