.PHONY: dev dev-down build test lint fmt migrate seed help

# === Docker compose helpers ===
DC := docker compose -f docker/docker-compose.yml
DC_DEV := $(DC) -f docker/docker-compose.dev.yml
DC_PROD := $(DC) -f docker/docker-compose.prod.yml

help:
	@echo "Available targets:"
	@echo "  make dev         - Start full stack with hot reload"
	@echo "  make dev-down    - Stop dev stack"
	@echo "  make build       - Build all images"
	@echo "  make test        - Run all tests (backend + frontend)"
	@echo "  make lint        - Lint everything"
	@echo "  make fmt         - Auto-format everything"
	@echo "  make migrate     - Run pending alembic migrations"
	@echo "  make seed        - Seed sample data"

dev:
	$(DC_DEV) up

dev-down:
	$(DC_DEV) down

dev-detached:
	$(DC_DEV) up -d
	@echo "Stack up. Logs: make logs"
	@echo "Health: curl http://localhost/api/health"

logs:
	$(DC_DEV) logs -f --tail=100

build:
	$(DC) build

test:
	$(DC_DEV) run --rm api pytest -v
	cd apps/web && pnpm test --run
	cd apps/widget && pnpm test --run

lint:
	$(DC_DEV) run --rm api ruff check .
	cd apps/web && pnpm lint
	cd apps/widget && pnpm lint

fmt:
	$(DC_DEV) run --rm api ruff format .
	cd apps/web && pnpm lint --fix

migrate:
	$(DC_DEV) run --rm api alembic upgrade head

seed:
	$(DC_DEV) run --rm api python scripts/seed.py

ps:
	$(DC_DEV) ps