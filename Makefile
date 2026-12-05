.PHONY: test lint format quick run analyze figures

test:
	uv run pytest

lint:
	uv run ruff check .
	uv run ruff format --check .

format:
	uv run ruff format .

quick:
	uv run python -c "print('not implemented until milestone M5'); raise SystemExit(1)"

run:
	uv run python -c "print('not implemented until milestone M5'); raise SystemExit(1)"

analyze:
	uv run python -c "print('not implemented until milestone M7'); raise SystemExit(1)"

figures:
	uv run python -c "print('not implemented until milestone M7'); raise SystemExit(1)"
