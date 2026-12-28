# World Cup 2026 Intelligence & Visual Match Simulator

A real-data football prediction, blind backtesting, tournament Monte Carlo, and
deterministic match-simulation platform.

## Readiness status

The source-backed statistical MVP is implemented. It can ingest official World Cup
fixtures/results and CC0 historical internationals, freeze cutoff-safe inputs, lock a
Poisson/Dixon-Coles prediction, evaluate it blindly, simulate the 48-team tournament,
and render one seeded event realization on a Three.js pitch.

No football data is bundled and no invented lineup, injury, player, weather, or market
facts are substituted when a licensed source is unavailable. Those fields appear as
coverage gaps and lower prediction confidence. Built-in network providers are registered
disabled; an operator must review current source terms before explicitly enabling them.

The current baseline is an auditable MVP model, not the final advanced ensemble described
in the architecture roadmap. It uses dynamic Elo, time-decayed scoring rates,
Dixon-Coles-adjusted score probabilities, and reproducible NumPy Monte Carlo. Gradient
boosting, player availability, tactical feeds, and out-of-time calibration require
additional licensed data and model validation before publication.

## Working product slices

- Provider-neutral ingestion with bounded HTTP retries, health checks, immutable raw
  archives, hashes, parser versions, provenance, coverage reports, and conflict records.
- Official FIFA 104-fixture coverage gate and materialization of teams, stages, groups,
  bracket slots, participants, venues, and correctly separated final/90-minute/extra-time
  scores.
- Moving and commit-pinned historical-results ingestion. A backtest can resolve the last
  public dataset commit strictly before its chosen cutoff.
- Bitemporal-style `as-known` and explicitly labelled `reconstructed` snapshots with a
  leakage validator that blocks target outcomes and post-cutoff evidence.
- Immutable feature snapshots, model versions, predictions, publications, simulations,
  backtests, comparisons, and audit records.
- Dynamic Elo, Poisson/Dixon-Coles score matrices, expected goals, 1X2 and knockout
  qualification probabilities, confidence/completeness, and seeded bulk Monte Carlo.
- Blind completed-match workflow: result-free candidate and locked responses, explicit
  reveal, Brier/log-loss/RPS/xG evaluation, metrics, and calibration buckets.
- Generic 48-team/12-group tournament engine with best-third ranking, bracket resolution,
  locked official results, extra time, penalties, and persisted advancement probabilities.
- Detailed semi-Markov event engine whose xG targets come from the locked prediction;
  deterministic replay, player/ball states, live statistics, commentary tokens, and
  WebSocket streaming.
- Responsive Next.js product pages for dashboard, matches, prediction detail, historical
  lab, backtesting, tournament simulation, administration, and Three.js playback.
- FastAPI OpenAPI surface, RBAC, Argon2 passwords, rotating refresh sessions, CSRF,
  idempotency keys, request/trace correlation, structured errors/logs, readiness, and
  Prometheus-compatible metrics.

## Architecture

```text
Browser -> Next.js / same-origin API proxy -> FastAPI HTTP + WebSocket
                                                   |       |       |
                                                   |       |       +-> S3 / MinIO
                                                   |       +----------> Redis / Celery
                                                   +------------------> PostgreSQL
```

This is a modular monolith with explicit ingestion, feature, prediction, backtesting,
tournament, and detailed-event boundaries. PostgreSQL is the durable source of truth;
Redis and WebSockets never hold the only copy of a result or replay.

```text
apps/api/                     FastAPI, workers, models, migrations, engines, tests
apps/web/                     Next.js, product features, Three.js player, tests
packages/shared-types/        Shared runtime-validated transport primitives
packages/simulation-contracts/ Playback state and event contracts
docs/                         Architecture, ADRs, source policy, operations
infrastructure/               Provider-neutral deployment and monitoring examples
```

## Prerequisites

- Node.js 24 LTS (`.node-version` / `.nvmrc`)
- pnpm 11.13 through Corepack
- Python 3.12+
- Docker with Compose for the complete local topology

## Docker quick start

Create local configuration and replace every placeholder secret:

```bash
cp .env.example .env
docker compose up --build -d
```

Create the first administrator without committing or echoing a password:

```bash
docker compose run --rm api world-cup-api create-admin --email admin@example.com
```

Register the built-in adapters. Registration deliberately leaves them disabled:

```bash
docker compose run --rm api world-cup-api register-providers
```

After the operator has independently reviewed the current provider terms, record that
review and enable each approved provider. Use the real review time, including its UTC
offset; do not copy the example timestamp:

```bash
docker compose run --rm api world-cup-api review-provider \
  --provider-key fifa.official.calendar \
  --reviewed-at 2026-01-01T00:00:00Z \
  --enable

docker compose run --rm api world-cup-api review-provider \
  --provider-key martj42.international_results \
  --reviewed-at 2026-01-01T00:00:00Z \
  --enable
```

Import the current official calendar/results and historical master dataset:

```bash
docker compose run --rm api world-cup-api sync-current-data
```

For a reconstructed historical prediction, ingest the repository revision that existed
strictly before its cutoff:

```bash
docker compose run --rm api world-cup-api sync-historical-snapshot \
  --cutoff 2026-07-15T19:00:00Z
```

Open the web application at `http://localhost:3000` and the OpenAPI documentation at
`http://localhost:8000/docs`. Liveness, readiness, and metrics are exposed at
`/health/live`, `/health/ready`, and `/metrics`.

## Local development

```bash
make bootstrap
docker compose up -d postgres redis minio
make migrate
```

Then run these in separate terminals:

```bash
make dev-api
make dev-web
```

## Verification

```bash
make lint
make typecheck
make test
make build
pnpm test:e2e
```

PostgreSQL and Redis integration tests activate when `TEST_DATABASE_URL` and
`TEST_REDIS_URL` are set. CI starts both services, applies all Alembic revisions, checks
model/migration drift, enforces backend coverage, builds production assets, runs browser
flows on desktop/mobile viewports, and validates the container definitions.

## Integrity boundaries

- The numeric model is the source of aggregate probabilities and event-engine targets.
- One watched replay is labelled with its mode and seed and is never presented as the
  aggregate prediction.
- Official completed results are locked in future-tournament simulations.
- A blind response never sends the real score before explicit reveal.
- `as-known` snapshots require evidence observed by cutoff. `reconstructed` snapshots
  require reliable publication evidence and are labelled separately.
- Published predictions are append-only; recomputation creates a new immutable revision.
- Production ingestion rejects test fixtures and synthetic observations.
- Provider terms, licenses, retention, attribution, and credentials remain operator-owned.

See [docs/data-sources.md](docs/data-sources.md),
[docs/architecture.md](docs/architecture.md), and [docs/adr](docs/adr/README.md) for the
full source and design policy.

## Production activation still requires

- Operator/legal approval for each enabled data provider and any required paid accounts.
- Managed PostgreSQL, Redis, immutable S3-compatible storage, secrets, backups, TLS,
  alerting, and an observability destination.
- A successful live ingestion dry-run with fixture/result counts and sampled conflict
  review.
- PostgreSQL/Redis integration, container, load, and deployment smoke tests in the target
  environment.
- Licensed lineup/injury/player/event feeds if those advanced product panels are expected
  to contain verified facts rather than explicit coverage gaps.
