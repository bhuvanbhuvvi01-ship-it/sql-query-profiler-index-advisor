.PHONY: install migrate seed dev-api dev-web lint typecheck test build up

install:            ## Install API (virtualenv) and web dependencies
	cd apps/api && python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
	cd apps/web && npm install

migrate:            ## Apply database migrations
	cd apps/api && .venv/bin/alembic upgrade head

seed:               ## Build the demo shop database and sample data
	cd apps/api && .venv/bin/python -m app.seed

dev-api:            ## API on :4000 with reload
	cd apps/api && .venv/bin/uvicorn app.main:app --reload --port 4000

dev-web:            ## Web on :3000
	cd apps/web && npm run dev

lint:
	cd apps/api && .venv/bin/ruff check . && .venv/bin/ruff format --check .
	cd apps/web && npm run lint

typecheck:
	cd apps/api && .venv/bin/mypy app tests
	cd apps/web && npm run typecheck

test:
	cd apps/api && .venv/bin/pytest -q
	cd apps/web && npm test

build:
	cd apps/web && npm run build

up:                 ## Whole stack in Docker
	docker compose up --build -d
