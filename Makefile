.PHONY: install lint fmt typecheck test check eval ingest

install:
	uv sync

lint:
	uv run ruff check .
	uv run ruff format --check .

fmt:
	uv run ruff format .
	uv run ruff check --fix .

typecheck:
	uv run mypy src tests scripts

test:
	uv run pytest

check: lint typecheck test

eval:
	uv run python scripts/evaluate.py

ingest:
	uv run python scripts/ingest.py
