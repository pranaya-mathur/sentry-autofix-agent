PYTHON ?= python3.12
UV ?= uv
export PYTHONPATH := .

.PHONY: setup doctor lint test test-unit test-integration test-security test-e2e demo up down verify migrate

setup:
	$(UV) sync
	mkdir -p artifacts workspaces .data config
	cp -n .env.example .env || true
	@echo "Setup complete. Edit .env as needed."

doctor:
	$(UV) run sentry-autofix doctor

lint:
	$(UV) run ruff check app tests scripts
	$(UV) run ruff format --check app tests scripts

test: test-unit

test-unit:
	$(UV) run pytest tests/unit -q

test-integration:
	$(UV) run pytest tests/integration -q -m integration

test-security:
	$(UV) run pytest tests/security -q -m security

test-e2e:
	$(UV) run pytest tests/e2e -q -m e2e

demo:
	$(UV) run sentry-autofix demo

up:
	docker compose up -d --build

down:
	docker compose down

migrate:
	$(UV) run alembic upgrade head

verify:
	$(UV) run python scripts/verify.py
