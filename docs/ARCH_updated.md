# ARCH.md

Architecture of the noise-characterization harness. `SPEC.md` defines what is measured; this file defines how the code is built.
If the two disagree, `SPEC.md` wins. Rules for the coding agent are in `AGENTS.md`.

---

## 1. Design principles

1. **Collect, parse, analyze are separate stages.** Raw model output is stored verbatim first. Parsing and analysis are re-runnable
   offline, so a parser fix never requires re-running models.
2. **Append-only data.** Nothing is updated or deleted. Corrections are new rows with a new version.
3. **Everything that can vary is configuration.** No hidden defaults. A hash of the config is stored with every run.
4. **One backend interface.** OpenAI-compatible chat completions covers llama.cpp server, Ollama, LM Studio, vLLM, and hosted
   endpoints. Differences live in config, not code.
5. **Pure analysis.** Metrics and statistics are pure functions over stored data. No model calls, deterministic given a seed.
6. **Testable without a model.** A scripted fake backend reproduces failures deterministically.

## 2. Data flow

```
configs/*.yaml ──► load + validate ──► config_hash, spec_version, git_commit
                                              │
corpus/ queries/ gold/ ──► prompt builder ────┤ (template_hash, prompt_hash)
                                              ▼
                              planner (deterministic job list, run_keys)
                                              ▼
                              scheduler (seeded shuffle / interleave)
                                              ▼
              executor ──► RateLimit ──► Retry ──► Backend (OpenAI-compatible)
                  │                                       │
                  ▼                                       ▼
          runs + attempts tables  ◄──────── raw response, usage, latency
                  │
                  ▼  (offline, re-runnable)
          parser (parser_version) ──► parsed table (status, cited ids)
                  │
                  ▼
          metrics (pure functions) ──► stats (cluster bootstrap)
                  │
                  ▼
          figures (make figures) ──► PNGs with spec_version + data hash
```

## 3. Repository layout

```
.
├── AGENTS.md  SPEC.md  ARCH.md  README.md  LICENSE
├── Makefile  pyproject.toml  .python-version  uv.lock (or pinned lockfile)
├── .env.example  .gitignore
├── configs/
│   ├── experiment.yaml          # conditions, run counts, seeds, execution policy
│   ├── models.yaml              # local roster
│   ├── hosted_models.yaml       # created before first hosted run
│   ├── quick.yaml               # synthetic-backend demo config used by `harness quick`
│   └── system_instruction.txt   # fixed system prompt (hashed as template_hash)
├── corpus/                      # D01.md ... D24.md (frozen at tag corpus-freeze)
├── queries/queries.yaml
├── gold/queries.yaml  gold/canaries.yaml
├── data/                        # runs.sqlite (gitignored by default), exports/
├── figures/                     # generated, never hand-edited
├── docs/
├── src/harness/
│   ├── config.py                # schema, loading, hashing, seed derivation
│   ├── provenance.py            # git commit, hardware probe, runtime/model metadata
│   ├── corpus.py                # load/validate corpus, queries, gold
│   ├── prompt.py                # deterministic prompt builder, template hash
│   ├── adapters/
│   │   ├── base.py              # ChatBackend protocol, ChatRequest, ChatResponse
│   │   ├── openai_compat.py     # the one real adapter
│   │   ├── retry.py             # RetryingBackend wrapper
│   │   ├── ratelimit.py         # RateLimitedBackend wrapper (token bucket)
│   │   └── fake.py              # ScriptedBackend (tests) and SyntheticBackend (seeded demo simulator)
│   ├── runner/
│   │   ├── planner.py           # job list and run_keys
│   │   ├── scheduler.py         # ordering policy
│   │   └── executor.py          # resumable execution loop
│   ├── storage/
│   │   ├── schema.sql           # DDL and append-only triggers
│   │   └── db.py                # append API, read API, no update/delete
│   ├── parse.py                 # parser (versioned)
│   ├── metrics/                 # one module per metric family, pure functions
│   ├── stats.py                 # cluster bootstrap, paired differences, ICC
│   ├── analysis.py              # builds analysis frames from the DB
│   ├── figures.py               # one function per figure
│   └── cli.py                   # argparse entry point
└── tests/
    ├── fixtures/                # tiny corpus + gold + scripted DB, separate from real corpus
    └── test_*.py
```

## 4. Dependencies

**DECISION:** keep the set small. Anything outside this list requires asking first (AGENTS.md).

- Runtime: `httpx`, `pyyaml`, `pydantic`, `numpy`, `pandas`, `matplotlib`.
- Dev: `pytest`, `ruff`.
- CLI: stdlib `argparse` (no CLI framework).
- Optional extra `embed` (for metric M6): a lightweight embedding library. Prefer an ONNX-based one over a full deep-learning
  framework to keep install size down; confirm the pinned embedding model is available in it at implementation time.
  If the extra is absent, M6 is skipped and the report says so.

## 5. Storage

SQLite in WAL mode, single writer. **Append-only is enforced by triggers**, not just by convention.

```sql
CREATE TABLE experiments (
  config_hash   TEXT PRIMARY KEY,
  spec_version  TEXT NOT NULL,
  git_commit    TEXT NOT NULL,
  config_json   TEXT NOT NULL,
  hardware_json TEXT,
  created_utc   TEXT NOT NULL
);

CREATE TABLE models (
  model_id        TEXT PRIMARY KEY,   -- e.g. local/qwen3-14b-q4_k_m, hosted/<provider-model>
  arm             TEXT NOT NULL CHECK (arm IN ('local','hosted')),
  provider_model  TEXT,
  file_sha256     TEXT,               -- local models
  quant           TEXT,
  runtime         TEXT,
  runtime_version TEXT,
  endpoint        TEXT,
  verified_json   TEXT                -- which fields were verified vs taken from config
);

CREATE TABLE runs (
  run_key           TEXT PRIMARY KEY, -- sha256(config_hash|model_id|condition|query_id|run_idx|retry_round)
  config_hash       TEXT NOT NULL REFERENCES experiments(config_hash),
  model_id          TEXT NOT NULL REFERENCES models(model_id),
  condition         TEXT NOT NULL,
  query_id          TEXT NOT NULL,
  run_idx           INTEGER NOT NULL,
  retry_round       INTEGER NOT NULL DEFAULT 0, -- 0 = first execution; +1 each time an infra_fail run is re-attempted
  seed              INTEGER NOT NULL,           -- same seed across retry rounds of one logical run
  temperature       REAL, top_p REAL, top_k INTEGER, min_p REAL, max_tokens INTEGER,
  num_ctx           INTEGER, prompt_cache INTEGER, thinking_setting TEXT,
  template_hash     TEXT NOT NULL,
  prompt_hash       TEXT NOT NULL,
  transport_status  TEXT NOT NULL CHECK (transport_status IN ('completed','infra_fail')),
  raw_response      TEXT,             -- verbatim text before any parsing
  raw_reasoning     TEXT,
  finish_reason     TEXT,
  prompt_tokens     INTEGER, completion_tokens INTEGER, reasoning_tokens INTEGER,
  latency_ms        INTEGER,
  attempts          INTEGER NOT NULL,
  started_utc       TEXT NOT NULL,
  ended_utc         TEXT NOT NULL,
  error             TEXT
);

CREATE TABLE attempts (               -- every try, including retried failures
  run_key     TEXT NOT NULL REFERENCES runs(run_key),
  attempt_idx INTEGER NOT NULL,
  outcome     TEXT NOT NULL,          -- ok | timeout | http_429 | http_5xx | conn_error | other
  detail      TEXT,
  started_utc TEXT NOT NULL,
  PRIMARY KEY (run_key, attempt_idx)
);

CREATE TABLE parsed (                 -- derived, versioned; re-parsing appends rows
  run_key        TEXT NOT NULL REFERENCES runs(run_key),
  parser_version TEXT NOT NULL,
  parse_level    INTEGER,             -- 1, 2, or NULL
  status         TEXT NOT NULL CHECK (status IN ('ok','format_fail','invalid_doc_id','infra_fail')),
  answer         TEXT,
  cited_json     TEXT,                -- JSON list, in model order
  truncated      INTEGER NOT NULL DEFAULT 0,
  created_utc    TEXT NOT NULL,
  PRIMARY KEY (run_key, parser_version)
);

CREATE TABLE canaries (               -- model-level gate before each batch (SPEC 5.4)
  model_id     TEXT NOT NULL REFERENCES models(model_id),
  config_hash  TEXT NOT NULL REFERENCES experiments(config_hash),
  canary_kind  TEXT NOT NULL CHECK (canary_kind IN ('head','tail')),
  passed       INTEGER NOT NULL,
  raw_response TEXT,
  prompt_tokens INTEGER,
  created_utc  TEXT NOT NULL,
  PRIMARY KEY (model_id, config_hash, canary_kind, created_utc)
);

-- For every table above:
CREATE TRIGGER no_update_<table> BEFORE UPDATE ON <table> BEGIN SELECT RAISE(ABORT,'append-only'); END;
CREATE TRIGGER no_delete_<table> BEFORE DELETE ON <table> BEGIN SELECT RAISE(ABORT,'append-only'); END;
```

Notes:
- `runs.transport_status` records only transport outcome. The quality status (`ok`, `format_fail`, `invalid_doc_id`) is derived in
  `parsed`, which keeps raw collection independent of parser logic. This matches SPEC section 6.
- A **logical run** is `(config_hash, model_id, condition, query_id, run_idx)`. It is **done** once a `runs` row with
  `transport_status = 'completed'` exists for it. `infra_fail` rows are kept but do not count as done: by default `harness run`
  re-attempts such logical runs as a new row with `retry_round + 1` (same seed), so history is never overwritten. The flag
  `--no-retry-infra` skips them.
- Analysis uses, per logical run, the row with the highest `retry_round`. Rounds and attempt counts are reported alongside
  availability (M9).
- Raw reasoning text is stored for inspection but excluded from `answer`.

## 6. Core interfaces

```python
# adapters/base.py
@dataclass(frozen=True)
class ChatRequest:
    model: str
    system: str
    user: str
    temperature: float
    top_p: float
    seed: int
    max_tokens: int
    extra: Mapping[str, Any]   # top_k, min_p, repeat_penalty, thinking controls, num_ctx

@dataclass(frozen=True)
class ChatResponse:
    text: str
    reasoning_text: str | None
    finish_reason: str | None
    prompt_tokens: int | None
    completion_tokens: int | None   # all generated tokens, including any reasoning tokens
    reasoning_tokens: int | None    # breakdown only; a subset of completion_tokens, never added to it
    latency_ms: int
    raw: Mapping[str, Any]     # full provider JSON, stored verbatim

class ChatBackend(Protocol):
    def complete(self, req: ChatRequest) -> ChatResponse: ...
    # raises TransportError(kind: "timeout"|"http_429"|"http_5xx"|"conn_error"|"other", detail: str)
```

- `OpenAICompatBackend` implements `ChatBackend` using `httpx`.
- `RetryingBackend(inner, policy)` and `RateLimitedBackend(inner, rpm)` wrap any backend (decorator pattern). Order: rate limit outermost
  per attempt, retry around the inner call. Each attempt is reported to the storage layer via a callback.
- `FakeBackend(script)` returns scripted outputs and raises scripted `TransportError`s keyed by `(query_id, run_idx)`.

```python
# config.py
def load_config(path) -> ExperimentConfig            # validates with pydantic
def config_hash(cfg) -> str                          # sha256 of canonical JSON
def derive_seed(base_seed, model_id, query_id, condition, run_idx) -> int   # SPEC 5.3
def run_key(config_hash, model_id, condition, query_id, run_idx, retry_round=0) -> str

# prompt.py
def build_prompt(corpus, query) -> tuple[str, str, str, str]   # system, user, template_hash, prompt_hash

# runner/planner.py
def plan_jobs(cfg, corpus, queries) -> list[Job]               # deterministic, sorted by run_key

# runner/scheduler.py
def order_jobs(jobs, policy, order_seed) -> list[Job]          # interleave (hosted) or group-by-model (local)

# runner/executor.py
def execute(jobs, backend, db, cfg) -> ExecutionReport         # skips existing run_keys; never raises on infra failure

# parse.py
PARSER_VERSION = "1"
def parse_output(text, corpus_ids) -> ParsedRun               # SPEC 3.4; pure

# metrics/*.py   (pure; inputs are plain Python / numpy / pandas structures)
def consistency(parsed_runs_by_query) -> dict[str, float]     # M1 per query
def accuracy(parsed_runs_by_query, gold) -> dict[str, float]  # M2 per query
def generated_tokens(runs) -> float                           # M3
def pairwise_jaccard(sets) -> float                           # M4
def rbo(list_a, list_b, p=0.9) -> float                       # M5
def icc1(values_by_group) -> float                            # M10
# ... one function per metric in SPEC section 7

# stats.py
# Two-stage bootstrap needs run-level data, because per-query statistics (e.g. the modal-set share C_q) must be
# recomputed after resampling runs within a query.
def cluster_bootstrap(runs_by_query, per_query_stat, B, seed) -> tuple[float, float]
    # runs_by_query: Mapping[query_id, Sequence[Run]]; per_query_stat: Callable[[Sequence[Run]], float]
    # resamples queries, then runs within each sampled query; returns the CI of mean_q per_query_stat
def paired_cluster_bootstrap(runs_a, runs_b, per_query_stat, B, seed) -> tuple[float, float]
    # same sampled query indices for both models; runs resampled independently per model; CI of the mean difference
```

## 7. Key behaviors

**Planner.** Produces the full job list from config alone: `models × conditions × queries × run_idx`, at `retry_round = 0`. Sorted by
`run_key` so the list is identical on every machine. Seeds come from `derive_seed`.

**Scheduler.** Seeded shuffle using `order_seed`. Hosted arm: interleaved across models. Local arm: grouped by model (one model loaded
at a time); within a model, shuffled across queries and runs. The scheduler never changes `run_key`s.

**Executor.**
1. Before each model's batch, run the head and tail canaries (SPEC 5.4) and record both. Tail passes: proceed. Head passes and tail
   fails: skip that model's jobs and report loudly. Both fail: proceed and flag `canary_inconclusive` in the report.
2. For each job whose logical run is not yet done (section 5 notes): build the request, call the backend through the wrappers,
   record attempts, write one `runs` row (raw response stored verbatim) with the appropriate `retry_round`.
3. Never raise on transport failure. After the retry budget is spent, write `transport_status = 'infra_fail'` and continue.
4. Graceful stop on SIGINT: finish the current run, flush, exit. Re-running the same command resumes.

**Parser stage.** `harness parse` reads `runs` rows that have no `parsed` row for the current `PARSER_VERSION`, classifies them, and
appends. Changing the parser means bumping `PARSER_VERSION`, which appends fresh rows and leaves old ones intact. Analysis always uses
one explicit `parser_version`.

**Provenance.** `provenance.py` collects git commit (and refuses to run with a dirty tree unless `--allow-dirty`, which is recorded),
hardware summary (CPU model, core count, total RAM, OS), and model/runtime metadata. For local runtimes it queries whatever metadata
endpoint the runtime exposes; any field it cannot verify is copied from config and flagged `unverified` in `models.verified_json`.
The harness does not start or stop model servers: the author starts the server, the harness checks reachability and records what it sees.

**Analysis frames.** `analysis.py` joins `runs`, `parsed`, and `models` into tidy pandas frames for one `(config_hash, parser_version)`.
Metrics receive plain structures, never the DB handle, so they can be tested with hand-built inputs.

**Figures.** One function per figure in SPEC section 9. Each writes a PNG and embeds `spec_version` and a SHA-256 of the exported
analysis frame in the footer. The thresholds `A_min`, `C_min`, `G_max` are read from config, never hard-coded.

## 8. Configuration example

```yaml
# configs/experiment.yaml
spec_version: "1.0.0-rc2"   # must equal the spec_version line in SPEC.md
base_seed: 20260101
order_seed: 20260102
bootstrap_seed: 20260101
bootstrap_B: 10000
conditions:
  primary: {temperature: 0.7, top_p: 0.95, runs_per_query: 20}
  floor:   {temperature: 0.0, top_p: 1.0,  runs_per_query: 10}
sampling_extras: {top_k: 0, min_p: 0.0, repeat_penalty: 1.0}
limits: {max_tokens: 512, max_tokens_reasoning: 2048}
execution:
  local:  {concurrency: 1, timeout_s: 600, max_retries: 6, backoff_base_s: 2, jitter: 0.25}
  hosted: {concurrency: 1, timeout_s: 120, max_retries: 6, backoff_base_s: 2, jitter: 0.25, rpm_cap: 30}
figures: {A_min: 0.50, C_min: 70, G_max: 400, pareto_min_points: 8}
```

```yaml
# configs/models.yaml
models:
  - id: local/liquid-1.2b
    arm: local
    endpoint: http://127.0.0.1:8080/v1
    served_name: <as exposed by the runtime>
    file_sha256: <fill from the downloaded file>
    quant: Q4_K_M
    thinking: {mode: none}
    num_ctx: 8192
    prompt_cache: true
```
API keys are read from environment variables named in config (`api_key_env: NIM_API_KEY`), never written to YAML.

## 9. CLI

| Command | Purpose |
|---|---|
| `harness doctor` | Check config, reachability, paths, git state, record provenance. No model calls except a one-token ping |
| `harness canary --model ID` | Run the end-of-corpus canary for one model |
| `harness plan --config PATH` | Print the job count and per-model estimate, no execution |
| `harness run --config PATH [--model ID] [--condition NAME]` | Execute (resumable) |
| `harness probe-noise --model ID` | Report, per query, the number of distinct cited sets (used for SPIKE S3 and corpus tuning) |
| `harness parse --parser-version V` | Parse unparsed runs, append to `parsed` |
| `harness analyze --config PATH` | Compute metrics and intervals, write tables to `data/exports/` |
| `harness figures --config PATH` | Generate figures from stored data |
| `harness export --out DIR` | Export runs and parsed rows as JSONL for sharing |
| `harness quick` | End to end on the synthetic backend and fixture corpus (`configs/quick.yaml`): plan, run, parse, analyze, figures. Output is watermarked synthetic |

Makefile targets: `test`, `lint`, `quick` (runs `harness quick`, minutes, synthetic data), `run CONFIG=...`, `analyze`, `figures`.

## 10. Testing strategy

All tests use the fixture corpus in `tests/fixtures/` and the `FakeBackend`. No test calls a real model.

| Area | Tests |
|---|---|
| Config | Hash is stable across key order; invalid config rejected; seed derivation matches hand-computed values and has no collisions across a full grid |
| Prompt | Same inputs give identical prompt and hash; query is always last; corpus order fixed |
| Parser | Each level succeeds and fails where specified; fenced JSON, extra prose, truncated JSON, wrong types, invalid IDs |
| Storage | UPDATE and DELETE are rejected on every table; duplicate `run_key` rejected |
| Backends | Retry honors budget and backoff (with an injected clock); rate limiter respects the cap; every attempt is recorded |
| Executor | The three canary outcomes (proceed, abort, proceed-with-flag) are each exercised with scripted responses; resume after a simulated mid-run crash yields the identical row set; `infra_fail` is recorded, not raised, and re-attempted with `retry_round + 1` and the same seed; canary failure skips the model |
| Metrics | Hand-computed expected values for M1 to M13 including ties, all-fail cells, single-run cells, and empty gold sets |
| Stats | Bootstrap on synthetic data with known parameters covers the truth at roughly the nominal rate; paired bootstrap is zero-centered for identical models |
| Figures | Rendering from a fixture DB succeeds and embeds `spec_version` and the data hash |
| Reproducibility | Running `plan` twice yields byte-identical output |

## 11. Build milestones (one coding-agent session each)

Prerequisite (human): SPEC.md spikes S1 to S8 recorded and the spec frozen at `1.0.0`. Corpus authoring may proceed in parallel
with M0 to M5, using the fixture corpus for tests.

| Milestone | Scope | Exit criterion |
|---|---|---|
| M0 Scaffold | Repo layout, pyproject, lockfile, Makefile, ruff, pytest, README skeleton | `make test` and `make lint` pass on the empty project |
| M1 Config and provenance | `config.py`, `provenance.py`, seed and key derivation | Config and seed tests pass |
| M2 Storage | `schema.sql`, `db.py`, append-only triggers | Append-only tests pass |
| M3 Corpus and prompt | Loaders, validation, prompt builder, template hash | Prompt tests pass on fixtures |
| M4 Backends | Adapter, retry, rate limit, fake backend | Backend tests with scripted failures pass |
| M5 Runner | Planner, scheduler, executor, canary, `doctor`, `plan`, `run`, `probe-noise` | Resume test passes; `make quick` completes on the fake backend |
| M6 Parse, metrics, stats | Parser, M1 to M13, bootstrap, ICC | Hand-computed metric tests and bootstrap coverage tests pass |
| M7 Analysis, figures, docs | `analysis.py`, `figures.py`, `analyze`, `figures`, `export`, README | Figures render from a fixture DB; a fresh clone runs `make quick` from the README alone |

Human steps between milestones: after M5, run `probe-noise` on the calibration model while tuning the corpus; create the
`corpus-freeze` tag; then run the pilot (SPEC Phase 3 sizing) before launching full runs.

## 12. Operational notes

- **Long runs:** disable sleep, keep the machine plugged in, and rely on resume. The executor flushes after every run.
- **Local servers:** start the model server manually with the settings recorded in `models.yaml` (context size, caching, threads).
  `harness doctor` records what it can verify and flags the rest.
- **Disk:** keep `data/runs.sqlite` out of git by default; publish via `harness export` JSONL and a release asset.
- **Secrets:** keys come from environment variables only. Logs and DB must never contain them; tests assert redaction.
- **Hosted arm politeness:** respect `rpm_cap`, keep concurrency at 1, and do not schedule runs back-to-back at the cap for hours.

## 13. Known design tradeoffs

- **Single-writer SQLite** limits concurrency, which is acceptable because concurrency is 1 by design.
- **Verbatim raw storage** grows the database (hundreds of KB per hundred runs of short outputs, more with long reasoning text). Acceptable
  at this scale. Reasoning text can be excluded from exports.
- **Sequential local models** mean model and time effects are confounded for the local arm. Timestamps are stored, and the write-up
  states this limitation.
- **One adapter** forgoes provider-specific features. That is deliberate: it keeps the harness portable and reproducible by others.
- **No LLM judge** keeps scoring deterministic and free, at the cost of regex-based accuracy that only suits fact-style queries.

## 14. File formats and config schema (normative)

### 14.1 Corpus
One file per document, `corpus/D07.md`, UTF-8, LF line endings:

```
---
id: D07
title: Short title
effective_date: 2026-01-15
status: current
---
Body text of the document.
```

`status` is one of `current`, `superseded`, `draft`. Documents are rendered in ascending `id` order using the header
`[DOC id=D07 | title=... | effective_date=... | status=...]` followed by the body (SPEC 3.1). Loading normalizes line endings to `\n`
and strips trailing whitespace on each line. IDs are `D` plus zero-padded digits.

### 14.2 Queries, gold, canaries
- `queries/queries.yaml`: list of `{id: Q01, class: U|D|C, text: "..."}`.
- `gold/queries.yaml`: list of `{id: Q01, gold_doc_ids: [D07], must_match: [regex, ...], must_not_match: [regex, ...]}`.
- `gold/canaries.yaml`: list of `{kind: head|tail, doc_id: D01, text: "...", must_match: [regex, ...]}`. The validator checks that the head
  canary's document is the first rendered document, the tail canary's is the last, and each `must_match` regex matches only that document.
- Validators raise on: duplicate IDs, gold IDs that do not exist, unknown classes, and missing gold for a query. Word-budget and
  per-document word-count checks (SPEC section 4) are warnings in default mode and errors under `--strict`.

### 14.3 Experiment config (`configs/experiment.yaml`)
Extends the example in section 8 with:

```yaml
models_file: configs/models.yaml
paths:
  corpus: corpus
  queries: queries/queries.yaml
  gold: gold/queries.yaml
  canaries: gold/canaries.yaml
  system_instruction: configs/system_instruction.txt
  db: data/runs.sqlite
  exports: data/exports
  figures: figures
```

`spec_version` in the config must equal the `spec_version` line in `SPEC.md`; `harness doctor` errors on a mismatch.

### 14.4 Models (`configs/models.yaml`)
```yaml
models:
  - id: local/liquid-1.2b
    arm: local                 # local | hosted
    calibration: true          # optional, default false
    backend: openai_compat     # openai_compat | synthetic
    endpoint: http://127.0.0.1:8080/v1
    served_name: <name the server exposes>
    api_key_env: null          # hosted only: name of an environment variable
    file_sha256: null          # local only; doctor errors if null for a real (non-synthetic) run
    quant: Q4_K_M
    num_ctx: 8192              # recorded description of server launch settings; not sent unless listed in request_overrides
    prompt_cache: true         # same
    send_extras: true          # send top_k, min_p, repeat_penalty in the request body (default true for local, false for hosted)
    reasoning:                 # how reasoning text is separated
      mode: none               # none | separate_field | delimiter
      delimiters: ["<think>", "</think>"]
    request_overrides: {}      # arbitrary JSON merged into the request body; recorded and part of the config hash
```
Vendor-specific switches (for example disabling thinking, or setting reasoning effort) are expressed only through `request_overrides`,
never hard-coded. When `send_extras` is false, `sampling_unverified = true` is recorded for the run.

### 14.5 Synthetic backend
`backend: synthetic` selects `SyntheticBackend`, a seeded simulator used by `harness quick` and tests. It parses the document IDs from the
prompt and, using only the request seed and per-query deterministic choices, emits plausible JSON with tunable parameters under a
`synthetic:` block (`stay_probability`, `format_fail_rate`, `invalid_doc_rate`, `mean_tokens`). Rules:
- Model IDs must start with `synthetic/`.
- Every response's `raw` field contains `{"synthetic": true}`.
- Any figure or exported table derived from `synthetic/` models carries a visible "SYNTHETIC DATA" watermark, and `figures` refuses to
  mix synthetic and real models in one figure.
- Synthetic data must never be described as results.

### 14.6 Observability
Use the stdlib `logging` module to stderr. The executor logs one line per run: progress counter, model, query, run index, status,
latency. CLI commands exit non-zero on any error and print a one-line summary on success.
