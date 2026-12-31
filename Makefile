SHELL := /bin/bash
BE := cd backend &&
WORKSPACE ?= frontier
DAYS ?= 90
DATE ?=
DEMO_PROJECT ?= fundthesia-demo
DEMO_ENV = PG_VOLUME_NAME=$(DEMO_PROJECT)_pgdata MINIO_VOLUME_NAME=$(DEMO_PROJECT)_minio APP_NETWORK_NAME=$(DEMO_PROJECT)_default BIND_HOST=127.0.0.1 PG_PORT=5435 API_PORT=8002 UI_PORT=5174 LLM_MODE=cache_only DEMO_USERS_ENABLED=1 DEMO_TOKEN=demo REVIEWER_TOKEN=reviewer ADMIN_TOKEN=
DEMO_COMPOSE = $(DEMO_ENV) docker compose -f docker-compose.yaml -p $(DEMO_PROJECT) --profile core

.PHONY: help dev test lint db migrate register backfill demo dump-demo eval eval-gate eval-record up up-full down golden-replay export-pack showcase ops-check
help:
	@grep -E '^[a-z-]+:.*?## ' $(MAKEFILE_LIST) | awk -F':.*?## ' '{printf "  %-16s %s\n", $$1, $$2}'

dev: ## install backend deps (uv)
	$(BE) uv sync --extra embed --extra er

test: ## L1 unit + integration tests (needs `make db`)
	$(BE) uv run pytest -q

lint: ## ruff
	$(BE) uv run ruff check .

db: ## start only postgres (port 5434) and create the test database
	docker compose --profile core up -d postgres
	@sleep 3; PGPASSWORD=frontier psql -h 127.0.0.1 -p 5434 -U frontier -d frontier -tc "select 1 from pg_database where datname='frontier_test'" | grep -q 1 || PGPASSWORD=frontier psql -h 127.0.0.1 -p 5434 -U frontier -d frontier -c "create database frontier_test"

migrate: ## alembic upgrade head
	$(BE) uv run alembic upgrade head

register: ## import packs, load the register (entities, exposure, theses), reconcile connections
	$(BE) uv run python -m services.cli --workspace $(WORKSPACE) --service register

backfill: ## connector backfill for the register, then the frontier pipeline (DAYS=90)
	$(BE) uv run python -m services.cli --workspace $(WORKSPACE) --service backfill --days $(DAYS)

eval: ## regenerate every number into docs/eval_numbers.json (cache_only, $0; L1-L5, baselines, probes, fingerprint)
	$(BE) LLM_MODE=cache_only uv run python -m services.cli --workspace $(WORKSPACE) --service eval --cache-only

eval-gate: ## CI promotion gate: working-tree change vs champion on frozen fixtures; non-zero exit on reject
	$(BE) LLM_MODE=cache_only uv run python -m services.cli --workspace $(WORKSPACE) --service eval --gate --cache-only

eval-record: ## make the current prompts/models/rules the gate champion (LIVE=1 records through the gateway: spends)
	$(BE) uv run python -m services.cli --workspace $(WORKSPACE) --service eval-record $(if $(LIVE),--live,)

golden-replay: ## replay a recorded day from the LLM cache with pinned versions, $0 (DATE=YYYY-MM-DD)
	$(BE) LLM_MODE=cache_only uv run python -m services.cli --workspace $(WORKSPACE) --service golden-replay $(if $(DATE),--date $(DATE),)

showcase: ## write docs/showcase.md (five insights and what happened next)
	$(BE) uv run python -m services.cli --workspace $(WORKSPACE) --service showcase

ops-check: ## dead-man + canary + watchdog checks; run from host cron, outside the worker
	$(BE) uv run python -m services.cli --workspace $(WORKSPACE) --service ops-check

export-pack: ## write a pack from the DB back to git layout (PACK=frontier)
	$(BE) uv run python -m services.cli --workspace $(WORKSPACE) --service pack-export $(PACK)

demo: ## isolated real-data demo on localhost:5174; refuses to overwrite existing data
	$(DEMO_COMPOSE) build api ui
	$(DEMO_COMPOSE) stop api worker
	$(DEMO_COMPOSE) up -d --wait postgres
	$(DEMO_COMPOSE) run --rm --no-deps -e LLM_MODE=cache_only api python -m data.hydrate
	$(DEMO_COMPOSE) up -d api ui
	@echo 'Demo: http://localhost:5174 (worker intentionally stopped; sources are not fetched).'

demo-start: ## reopen existing isolated demo without restoring or fetching sources
	$(DEMO_COMPOSE) up -d postgres api ui

dump-demo: ## export sanitized public research from a disposable clone (uses backend DATABASE_URL)
	$(BE) uv run python -m data.export_demo --workspace $(WORKSPACE) --export

up: ## core profile
	docker compose --profile core up -d --build
up-full: ## everything (minio, mlflow, browser-service, sandbox)
	docker compose --profile full up -d --build
down:
	docker compose --profile full down
