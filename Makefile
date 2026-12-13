.PHONY: test test-integration test-model test-demo lint up down eval eval-retrieval

test:
	uv run pytest

test-integration:
	uv run pytest -m integration

test-model:
	uv run pytest -m model -v

test-demo:
	uv run pytest -m demo -v

lint:
	uv run ruff check incident_system tests demo eval
	uv run pyright

up:
	docker compose up -d --build

down:
	docker compose down -v

eval-retrieval:
	uv run python -m eval.run_retrieval

eval:
	uv run python -m eval.run_eval --runs 3
