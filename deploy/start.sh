#!/bin/sh
set -eu
: "${DATABASE_URL:?Set a dedicated PostgreSQL URL}"
: "${GENIE_STATE_KEY:?Set a persistent Fernet key}"
python -c 'import os; from cryptography.fernet import Fernet; Fernet(os.environ["GENIE_STATE_KEY"].encode())'
python -m app.dataset
alembic upgrade head
python -m app.seed_data
exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}" --workers 1
