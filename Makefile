.PHONY: test test-integration lint up down eval

test:
	uv run pytest

test-integration:
	uv run pytest -m integration

lint:
	uv run ruff check incident_system tests
	uv run pyright

up:
	docker compose up -d --build

down:
	docker compose down -v

eval:
	uv run python -m eval.run_eval --runs 3
