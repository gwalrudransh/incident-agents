.PHONY: test test-integration test-demo lint up down eval

test:
	uv run pytest

test-integration:
	uv run pytest -m integration

test-demo:
	uv run pytest -m demo -v

lint:
	uv run ruff check incident_system tests demo eval
	uv run pyright

up:
	docker compose up -d --build

down:
	docker compose down -v

eval:
	uv run python -m eval.run_eval --runs 3
