# Phase 1 foundation report

Status: implemented and locally verified within the available environment  
Completed: 2026-07-15

## Scope delivered

Phase 1 establishes a runnable, provider-neutral application foundation:

- strict monorepo and toolchain configuration;
- Next.js web shell, authentication entry point, protected administration boundary,
  server-state provider, health UI, and transient playback state;
- FastAPI application factory, PostgreSQL/Redis resource lifecycle, authentication,
  authorization, audit, health, structured errors, and Celery worker boundary;
- Alembic-managed identity, audit, and competition schema;
- Docker Compose development topology, container definitions, monitoring stubs, and CI;
- unit, API, migration, browser, lint, type, formatting, and build checks.

It does not claim to deliver football ingestion, predictions, backtests, tournament
simulation, or PixiJS playback. No runtime football fixture or invented model output is
included. Those capabilities remain behind later phase gates.

## File inventory

### Workspace and operations

- `package.json`, `pnpm-lock.yaml`, `pnpm-workspace.yaml`, `turbo.json`
- `tsconfig.base.json`, `eslint.config.mjs`, `.node-version`, `.nvmrc`,
  `.python-version`
- `.env.example`, `.gitignore`, `.dockerignore`, `.editorconfig`, `.prettierignore`
- `Makefile`, `docker-compose.yml`, `SECURITY.md`
- `.github/workflows/ci.yml`
- `infrastructure/deployment/README.md`
- `infrastructure/monitoring/prometheus.yml`
- `infrastructure/monitoring/otel-collector.yml`

### Backend

- `apps/api/pyproject.toml`, `Dockerfile`, `README.md`, `alembic.ini`
- `apps/api/app/main.py`
- `apps/api/app/api/**`: routers, health, auth, and administrator endpoints
- `apps/api/app/core/**`: settings, security, errors, and structured logging
- `apps/api/app/database/**`: declarative base, naming, engine, and sessions
- `apps/api/app/middleware/**`: request IDs and CSRF enforcement
- `apps/api/app/models/**`: identity, audit, and competition entities
- `apps/api/app/repositories/**`, `schemas/**`, and `services/**`
- `apps/api/app/workers/celery_app.py` and `apps/api/app/cli.py`
- `apps/api/alembic/versions/0001_auth_and_audit.py`
- `apps/api/alembic/versions/0002_competition_core.py`
- `apps/api/tests/api/**`, `integration/**`, and `unit/**`

### Frontend and shared packages

- `apps/web/app/**`: dashboard, login, administration, health, API routes, and error
  boundaries
- `apps/web/components/**`: responsive shell, providers, and health card
- `apps/web/features/auth/**`, `lib/**`, `stores/**`
- `apps/web/tests/**`, `e2e/foundation.spec.ts`, `vitest.config.ts`, and
  `playwright.config.ts`
- `apps/web/package.json`, framework configuration, and `Dockerfile`
- `packages/ui/**`: Tailwind theme and shadcn-style source components
- `packages/shared-types/**`: runtime-validated health, problem, session, and role
  contracts
- `packages/simulation-contracts/**`: seed, playback, coordinate, and event contracts

### Architecture

- `docs/architecture.md`
- `docs/adr/README.md` and ADRs 0001 through 0005
- this implementation report

## Database foundation

Migration 0001 creates fixed role codes, users, user-role assignments, rotating refresh
sessions, and immutable-style audit events. It seeds roles only; it does not create a
default user or password.

Migration 0002 creates tournament formats, tournaments, stages, groups, memberships,
teams, players, coaches, venues, matches, participants, and official results. Official
results are physically separate from fixture metadata so blind response models do not
accidentally serialize outcomes. Provenance, time-aware observations, snapshots,
features, and predictions are intentionally deferred until their owning vertical slices.

## Verification record

| Check                                         | Result                                                   |
| --------------------------------------------- | -------------------------------------------------------- |
| Prettier workspace check                      | Passed                                                   |
| ESLint across four TypeScript workspaces      | Passed, zero warnings                                    |
| Strict TypeScript across four workspaces      | Passed                                                   |
| Vitest and React Testing Library              | 5 files, 8 tests passed                                  |
| Frontend coverage run                         | Passed; 64.63% statements reported, no Phase 1 threshold |
| Next.js optimized production build            | Passed                                                   |
| Playwright desktop and mobile Chromium        | 10 tests passed                                          |
| Ruff format and lint                          | Passed                                                   |
| Strict mypy                                   | Passed, 45 source files                                  |
| FastAPI/SQLAlchemy pytest suite               | 25 passed; 2 external-service tests skipped locally      |
| Backend fast-test coverage                    | 81.24%, above the 75% CI gate                            |
| Alembic SQLite upgrade, downgrade, re-upgrade | Passed                                                   |
| Alembic model/schema drift check              | Passed                                                   |
| Compose YAML parse and service inventory      | Passed; seven services and three volumes                 |

The optimized Next build and Playwright server were run outside the filesystem/network
sandbox because Turbopack legitimately binds an internal localhost worker port. They
completed successfully. Playwright uses port 3100 and left the unrelated process already
using port 3000 untouched.

## Unavailable local checks

Docker is not installed on the inspected host, so `docker compose config`, image builds,
and the full seven-service boot could not be executed locally. No PostgreSQL or Redis test
service was available during the final root test run, so those two integration tests were
skipped. CI provisions PostgreSQL and Redis, applies migrations, checks schema drift, and
runs the full suite. Container configuration and image builds also have a dedicated CI
job.

The host default Node version is 25.8.1, which is end-of-life and emits the expected
engine warning. Validation succeeded, but development and CI are pinned to Node 24.18.0
LTS.

## Integration issues found and corrected

- Root mypy originally missed the backend configuration; commands now run inside the API
  package so strict settings and Celery overrides are applied.
- Library lint scripts could not resolve ESLint; the shared TypeScript lint toolchain and
  configuration now live at the workspace root.
- The browser session contract did not allow a nullable backend display name; the shared
  schema now matches the OpenAPI response.
- Login errors now understand both the BFF error envelope and FastAPI's flat structured
  problem response, with browser coverage for the latter.
- pnpm dependency builds are explicitly allowlisted and the lockfile is committed.
- Playwright's original port conflicted with an unrelated existing server; browser tests
  now use an isolated default port.

## Exit decision

The Phase 1 code, migrations, tests, documentation, and local verification are complete.
The remaining unverified checks are environment-specific and are represented in CI rather
than hidden. Phase 2 may begin only after real data-source access, licensing, attribution,
timestamp semantics, retention, and automated-access permission are agreed.
