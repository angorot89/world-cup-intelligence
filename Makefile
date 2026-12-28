.PHONY: bootstrap dev dev-web dev-api format lint typecheck test test-api test-web build migrate compose-up compose-down compose-logs check

bootstrap:
	corepack enable
	pnpm install
	python3.12 -m venv .venv
	.venv/bin/python -m pip install --upgrade pip
	.venv/bin/python -m pip install -e 'apps/api[dev]'

dev:
	docker compose up --build

dev-web:
	pnpm dev:web

dev-api:
	.venv/bin/uvicorn app.main:app --reload --app-dir apps/api

format:
	pnpm format
	.venv/bin/ruff format apps/api

lint:
	pnpm lint
	.venv/bin/ruff check apps/api

typecheck:
	pnpm typecheck
	cd apps/api && ../../.venv/bin/mypy app

test: test-web test-api

test-web:
	pnpm test

test-api:
	.venv/bin/pytest apps/api

build:
	pnpm build

migrate:
	cd apps/api && ../../.venv/bin/alembic upgrade head

compose-up:
	docker compose up --build -d

compose-down:
	docker compose down

compose-logs:
	docker compose logs -f --tail=200

check: lint typecheck test build
