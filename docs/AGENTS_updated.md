# AGENTS.md

Project: a noise-characterization harness for LLM "generative engines".
It sends fixed queries over a fixed fictional corpus to a model many times, stores every raw output,
and measures how stable and how accurate the cited sources and answers are.
The goal is a harness that strangers can clone and reproduce. Reproducibility beats cleverness.

## Scope discipline
- Do only what the current task asks. Do not touch unrelated features, files, or configs unless strictly necessary.
  If something unrelated looks wrong, mention it in your summary instead of fixing it.
- Do not add dependencies without asking first, and say why one is needed.
- Do not refactor working code as a side effect of another task.

## Frozen decisions
- `SPEC.md` is the source of truth for metrics, sampling policy, citation definition, failure handling, and run counts.
  Never edit it. If you think it is wrong, write the proposal in your summary and stop.
- `corpus/`, `queries/`, and `gold/` are read-only once the `corpus-freeze` git tag exists. Never edit them after that.
- Do not change the model list or sampling parameters unless the task says so.

## Debugging
- When a test, run, or command fails, show the exact command and its full output (stderr, stack trace) before proposing a fix.
- No speculative patches. If you lack diagnostic output, run the command that produces it first.

## Reproducibility
- Pin the Python version (`.python-version`) and pin all dependencies in a lockfile.
- Every run is driven by a YAML file in `configs/`. No hidden defaults in code. Store a hash of the config with every run.
- Every stored run row must include: `spec_version`, `config_hash`, git commit, model id, model file sha256 (local models)
  or provider model string (hosted), quantization, runtime name and version, endpoint, temperature, top_p, seed,
  max_tokens, prompt-template hash, hardware summary, start and end timestamps, prompt/completion/reasoning token counts, latency.
- Per-run seeds are derived deterministically from a base seed and run index, and logged. Never reuse a seed across runs
  within one experiment.
- Use explicit seeded RNG objects. No global random state.
- Make no network calls except to the configured model endpoint. No telemetry.
- Store the raw model response verbatim before parsing. Parsing is a separate stage that can be re-run offline.

## Data integrity
- Storage is append-only (SQLite or JSONL). Never overwrite or delete rows.
- Never discard a failed or unparsable output. Record it with a status. Classify every run as one of:
  `ok`, `format_fail` (model produced invalid output), `invalid_doc_id` (cited a document that does not exist),
  `infra_fail` (timeout, 429, 5xx, connection error after all retries). Model-quality metrics and infrastructure availability
  are reported separately. Do not mix them.
- The runner must be resumable and idempotent on the logical run (config_hash, model, condition, query_id, run_index). Re-attempts of `infra_fail` runs append a new row with an incremented `retry_round`; they never overwrite.
- Randomize and interleave run order across models and queries (seeded). Keep concurrency low and configurable.
- Per-request timeout, exponential backoff with jitter on 429/5xx/timeouts, a configurable requests-per-minute cap, and
  every retry logged.
- API keys only from environment variables. Never write keys to files, logs, or the database. Keep `.env` in `.gitignore`
  and provide `.env.example`.

## Analysis
- Analysis code consists of pure functions over stored data. No model calls. Deterministic given a seed.
- Use a cluster bootstrap with queries as the resampling unit. Fix and log the bootstrap seed. Every plotted point gets
  confidence intervals on both axes.
- Every figure is produced by a script from the stored data (`make figures`). No manual edits. Embed `spec_version` and a
  data hash in each figure.

## Structure
- Layout: `src/harness/{adapters,runner,storage,metrics,analysis}`, `tests/`, `configs/`, `corpus/`, `queries/`, `gold/`, `docs/`.
- One backend adapter: OpenAI-compatible chat completions. It must work with llama.cpp server, Ollama, LM Studio, and hosted
  OpenAI-compatible endpoints by changing only config.
- Type hints everywhere. Format and lint with ruff. Small functions. No clever abstractions.

## Cross-platform
- The author develops on Windows (PowerShell). Others may use Linux or macOS. Everything must work on all three.
- Use `uv` for environments and `uv run` for commands. Pin Python 3.12 in `.python-version`.
- `make` is optional on Windows. Makefile recipes must be thin wrappers around plain `uv run ...` commands with no bash-only syntax,
  and the README must list the plain command next to every make target. If `make` is unavailable, run the equivalent `uv run`
  command, say so, and show its output.
- Read and write every text file as UTF-8 with an explicit `encoding="utf-8"`.
- Normalize line endings to `\n` when loading corpus, queries, gold, and templates, so prompt hashes are identical on every OS.
  `.gitattributes` enforces LF in the repo.
- Use `pathlib`. Never hard-code path separators.
- If a dependency install or network call is blocked by your sandbox, stop and tell the author the exact command to run.
  Do not work around the sandbox.

## Testing and commands
- Use pytest. Required unit tests: URL/doc-ID canonicalizer, output parser, every metric (with hand-computed expected values),
  the bootstrap (on synthetic data with a known answer), and runner resume behavior.
- Tests must use a deterministic fake backend and must never call a real model.
- Keep these commands working: `make test`, `make quick` (tiny model, finishes in minutes), `make run CONFIG=...`,
  `make analyze`, `make figures`.
- Run `make test` before saying a task is done, and show the output.

## Definition of done
Report, in this order: files changed, files deliberately left untouched, `make test` output, and open questions.
Update the README if any command or behavior changed. Do not bump `spec_version` unless explicitly told to.
