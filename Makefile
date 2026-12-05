.PHONY: test lint format quick run analyze figures

test:
	uv run pytest

lint:
	uv run ruff check .
	uv run ruff format --check .

format:
	uv run ruff format .

quick:
	uv run harness quick

run:
	uv run harness run --config "$(CONFIG)"

analyze: CONFIG ?= configs/experiment.yaml
analyze:
	uv run harness analyze --config "$(CONFIG)"

figures: CONFIG ?= configs/experiment.yaml
figures:
	uv run harness figures --config "$(CONFIG)"
