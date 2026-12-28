# World Cup Intelligence

**Football forecasting · Blind backtests · 3D replay**

What could a model have predicted before kickoff? Freeze the evidence available at a chosen time, lock a forecast, then reveal the result and score it. Replay one possible match or simulate how the whole tournament could unfold.

![Match analysis with outcome probabilities, expected goals and data coverage](docs/screens/match.png)

## From evidence to replay

| Stage | How it works |
| --- | --- |
| Freeze | Keep source timestamps and reject evidence that arrived after the cutoff. |
| Predict | Combine Elo and recent scoring rates with a Dixon–Coles adjustment for low scores. |
| Evaluate | Reveal the result after locking the prediction. Compare Brier score, log loss and ranked probability score. |
| Explore | Run seeded Monte Carlo simulations of the 48-team tournament or inspect the event timeline on a Three.js pitch. |

![Three.js replay and selectable match events](docs/screens/replay.png)

Both captures use the [browser test fixtures](apps/web/e2e/fixtures/product.ts). The replay displays only the coordinates supplied by the event feed. A fresh installation has an empty dashboard.

## Run locally

Install Docker with Compose v2. From the repository root, run `cp .env.example .env`. Set a random `JWT_SECRET` of at least 32 characters and replace the development credentials. Keep the PostgreSQL password in `DATABASE_URL` in sync with `POSTGRES_PASSWORD`, and match the S3 credentials to the MinIO account.

```sh
docker compose up --build -d
docker compose run --rm api world-cup-api create-admin --email admin@example.com
docker compose run --rm api world-cup-api register-providers
```

Open [the dashboard](http://localhost:3000) or [FastAPI docs](http://localhost:8000/docs). Providers start disabled. See the [operations guide](OPERATIONS.md#docker-quick-start) for source review, activation and the first sync. Stop the stack with `docker compose down`.

## Check the model locally

Use Python 3.12+ for the backend suite. PostgreSQL and Redis integration tests are separate.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -e 'apps/api[dev]'
.venv/bin/python -m pytest apps/api/tests --ignore=apps/api/tests/integration
```

[Architecture](docs/architecture.md) · [Source policy](docs/data-sources.md) · [API guide](apps/api/README.md) · [Development and operations](OPERATIONS.md)
