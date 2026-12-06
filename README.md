# noise-harness

The harness measures how stable and how accurate a model's cited sources and answers are when the same query is run many times over a fixed, closed, fictional corpus that contains ambiguity. It is a proxy for generative-engine noise, not a measurement of real search-grounded engines.

Status: spec 1.0.0-rc3, milestones M0 through M7 implemented; real data authoring and human admission gates remain outstanding.

## Authority

The root [SPEC.md](SPEC.md) (rc3), [ARCH.md](ARCH.md), and [AGENTS.md](AGENTS.md) govern the implementation, including the spec-version guard. See [implementation decisions](docs/DECISIONS.md) and [spike records](docs/spike-results.md).

## Setup

Install uv and run setup commands from the repository root. Harness commands work from any repository subdirectory: the CLI walks upward to the first directory containing `pyproject.toml` and `src/harness`, and resolves default and relative config paths against that root. Absolute config paths are accepted; paths inside configs remain relative to the repository root. A missing root or config file produces a one-line error naming the path. Python 3.12 is pinned in `.python-version`; `uv sync` installs the package in editable mode and the locked runtime and development dependencies. Environment activation is unnecessary with `uv run`.

Windows PowerShell:

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
```

Open a new PowerShell session, then:

```powershell
uv sync
uv run pytest
uv run ruff check .
uv run ruff format --check .
uv run harness quick
```

Linux/macOS:

```sh
curl -LsSf https://astral.sh/uv/install.sh | sh
```

Open a new terminal, then:

```sh
uv sync
uv run pytest
uv run ruff check .
uv run ruff format --check .
uv run harness quick
```

GNU Make is optional. It is not installed by the harness. Ruff formatting excludes the protected authority documents and any new documentation whose code blocks Ruff would reformat.

| Make target | Plain command |
|---|---|
| `make test` | `uv run pytest` |
| `make lint` | `uv run ruff check .`, then `uv run ruff format --check .` |
| `make format` | `uv run ruff format .` |
| `make quick` | `uv run harness quick` |
| `make run CONFIG=configs/experiment.yaml` | `uv run harness run --config configs/experiment.yaml` |
| `make analyze` | `uv run harness analyze --config configs/experiment.yaml` |
| `make figures` | `uv run harness figures --config configs/experiment.yaml` |

`make run` requires `CONFIG=...`. Analyze and figures accept `CONFIG=...` to override their default config. All CLI commands expose `--help`.

## Synthetic quick demo

```text
uv run harness quick
uv run harness quick
```

Quick runs `configs/quick.yaml` over eight fixture documents and six queries with three seeded synthetic models, including a calibration model. It plans, runs, parses, analyzes, and draws four figures. The second invocation adds zero new run rows. Demo output is synthetic and never results. Tables and figures carry `SYNTHETIC DATA`; figures reject mixing synthetic and real model IDs.

The append-only database is `data/quick/runs.sqlite`, CSV/JSON exports are in `data/quick/exports/`, and PNG files are in `figures/quick/`. They are generated artifacts ignored by git. Quick allows a dirty tree and records that choice. Real `corpus/`, `queries/`, and `gold/` contain only placeholders.

Inspect the plan without executing:

```text
uv run harness plan --config configs/quick.yaml
```

## Real local workflow

The author must create and validate the real corpus, gold labels, and head/tail canaries in ARCH section 14 formats, perform the human gates, and record spike checks before collecting real data. No weights, licenses, or hosted roster are supplied.

Start an OpenAI-compatible server yourself (llama.cpp, Ollama, LM Studio, or a compatible hosted endpoint). In `configs/models.yaml`, select the server's exact `served_name`, endpoint ending in `/v1`, model file SHA-256, quantization, runtime name/version, and documented context/cache settings. Configure `reasoning` and vendor-specific `request_overrides` after S6. The adapter sends POST `/chat/completions`; `num_ctx` and prompt caching describe server launch settings and are sent only if explicitly added to `request_overrides`. `send_extras: false` omits top_k/min_p/repeat_penalty and records sampling as unverified.

For hosted services, set `api_key_env` to the name of an environment variable and set its value in the shell. Never place keys in YAML or tracked files. `.env.example` documents the NIM variable; `.env` is ignored and is not loaded automatically. Headers and keys are never logged. The author must define and commit the hosted roster before the first hosted run.

Run readiness checks; the supplied real config deliberately reports the empty corpus, null hashes, and unavailable servers until the author configures them:

The corpus validator and doctor reject whole-token corpus document IDs in the system instruction; examples must use placeholders. Canary facts are matched against the raw response text regardless of JSON validity or citations.

```text
uv run harness doctor --config configs/experiment.yaml
uv run harness doctor --config configs/experiment.yaml --strict
```

With admitted models and a clean committed tree:

```text
uv run harness plan --config configs/experiment.yaml
uv run harness run --config configs/experiment.yaml
uv run harness parse --config configs/experiment.yaml --parser-version 1
uv run harness analyze --config configs/experiment.yaml --parser-version 1
uv run harness figures --config configs/experiment.yaml
uv run harness export --config configs/experiment.yaml --out data/shared
```

Run supports `--model`, `--condition`, `--no-retry-infra`, and explicit `--allow-dirty` (recorded in provenance). SIGINT finishes and flushes the current run, then exits; rerunning resumes. Completed logical runs are skipped. Infrastructure failures are reattempted with the same seed and an incremented retry round, appending rows and preserving history. Analysis selects the latest retry round; quality and infrastructure availability remain separate. Canary outcomes can abort a model or report `canary_inconclusive`.

```text
uv run harness canary --config configs/experiment.yaml --model local/liquid-1.2b
uv run harness probe-noise --config configs/experiment.yaml --model local/liquid-1.2b
```

Probe-noise collects/resumes the selected model's configured runs and reports distinct parsed primary citation sets by query. Parsing and analysis never call a model. Retry attempts and run progress go to stderr; failures exit nonzero with a concise diagnostic.

## Outputs and interpretation

Analysis writes `model_summary.csv`, `per_query.csv`, `paired_differences.csv`, `noise_floor.csv`, `status_counts.csv`, and `meta.json`. Tables include query-cluster confidence intervals, the parser/spec versions, and a hash of the analysis frame. Generated tokens equal completion_tokens, which already include reasoning. Missing telemetry remains missing. Optional embedding similarity is skipped unless an explicit pinned local embedder is supplied; no optional dependency or model is downloaded.

Four scripted figures show consistency versus generated tokens (log x), accuracy versus consistency, noise floor, and consistency by class. Numeric coordinates have confidence intervals on both axes; query class is categorical. Calibration models use hollow markers and are excluded from highlighted eligibility and paired comparisons. Accuracy gates and thresholds come from YAML. The Pareto line requires eight eligible models. Incomplete cells are flagged and the affected model-condition points are excluded from plots.

All charts carry the closed-fictional-corpus scope, spec version, and analysis-frame hash. With only 12 real queries, query-cluster intervals are coarse; the six-query demo is smaller still. These files make no claim about real search-grounded engines or production GEO performance.
