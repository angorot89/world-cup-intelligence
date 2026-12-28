# World Cup Intelligence API

FastAPI application and Celery worker for provenance-backed ingestion, cutoff-safe
features, immutable predictions, blind backtests, tournament simulation, and detailed
seeded replays.

The API never creates production tables on startup or inserts default football data.
Apply migrations and create an administrator explicitly:

```bash
python -m pip install -e '.[dev]'
alembic upgrade head
world-cup-api create-admin --email admin@example.com
uvicorn app.main:app --reload
```

The administrator command prompts for a password. `WORLD_CUP_ADMIN_PASSWORD` is accepted
only for non-interactive secret-injection systems.

## Provider activation

```bash
world-cup-api register-providers
world-cup-api review-provider \
  --provider-key fifa.official.calendar \
  --reviewed-at <actual-time-with-UTC-offset> \
  --enable
world-cup-api review-provider \
  --provider-key martj42.international_results \
  --reviewed-at <actual-time-with-UTC-offset> \
  --enable
world-cup-api sync-current-data
```

`register-providers` always registers built-ins disabled. Neither the application nor a
deployment script accepts provider terms on the operator's behalf. Use
`sync-historical-snapshot --cutoff <kickoff-or-earlier>` when a reconstructed blind run
needs a commit-pinned historical dataset.

## Verification

```bash
ruff format --check .
ruff check .
mypy app
pytest
```

Fast tests use SQLite and a fake Redis boundary. Set `TEST_DATABASE_URL` and
`TEST_REDIS_URL` for real PostgreSQL/Redis integration tests. Infrastructure endpoints are
`/health/live`, `/health/ready`, and `/metrics`; readiness checks database connectivity,
Redis, and the current Alembic revision.
