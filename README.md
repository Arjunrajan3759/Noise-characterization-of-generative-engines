# noise-harness

The harness measures how stable and how accurate a model's cited sources and answers are when the same query is run many times over a fixed, closed, fictional corpus that contains ambiguity. It is a proxy for generative-engine noise. It is not a measurement of real search-grounded engines.

Status: spec 1.0.0-rc2, under construction, milestone M6.

The current authority documents are [SPEC rc2](docs/SPEC_updated.md), [updated architecture](docs/ARCH_updated.md), and [updated agent instructions](docs/AGENTS_updated.md). The root copies are retained unchanged. Run commands from the repository root. `uv run harness parse --config PATH --parser-version 1` appends offline parse rows without altering raw outputs. Embedding similarity is reported as skipped unless an explicit pinned local embedder is supplied.

`uv run harness plan --config configs/quick.yaml` prints a deterministic job plan. `uv run harness quick` runs the synthetic fixture demo with append-only resume; its output is synthetic and never results. The parse, analysis, and figure stages are added in M6 and M7. Ordinary `uv run harness run --config PATH` refuses a dirty working tree unless `--allow-dirty` is passed, and records that choice. `uv run harness doctor --config PATH` reports readiness without starting a server.

## Setup

Install uv if needed, then run these commands from the repository root. `uv sync` uses Python 3.12 from `.python-version`, installs the package in editable mode, and includes the development dependencies. Environment activation is unnecessary when using `uv run`.

### Windows PowerShell

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
```

Open a new PowerShell session after installing uv, then:

```powershell
uv sync
uv run pytest
uv run ruff check .
uv run ruff format --check .
```

### Linux/macOS

```sh
curl -LsSf https://astral.sh/uv/install.sh | sh
```

Open a new terminal after installing uv, then:

```sh
uv sync
uv run pytest
uv run ruff check .
uv run ruff format --check .
```

## Commands

GNU Make is optional; each target's plain command is shown below. Remaining stubs print their milestone message and exit with status 1.

Ruff formatting excludes the protected source documents: `AGENTS.md`, `SPEC.md`, `ARCH.md`, and `docs/spike-results.md`.

| Make target | Plain command |
|---|---|
| `make test` | `uv run pytest` |
| `make lint` | `uv run ruff check .` followed by `uv run ruff format --check .` |
| `make format` | `uv run ruff format .` |
| `make quick` | `uv run harness quick` |
| `make run CONFIG=...` | `uv run python -c "print('not implemented until milestone M5'); raise SystemExit(1)"` |
| `make analyze` | `uv run python -c "print('not implemented until milestone M7'); raise SystemExit(1)"` |
| `make figures` | `uv run python -c "print('not implemented until milestone M7'); raise SystemExit(1)"` |

## Project documents

- [Specification](SPEC.md)
- [Architecture](ARCH.md)
- [Agent instructions](AGENTS.md)
- [Spike results](docs/spike-results.md)
