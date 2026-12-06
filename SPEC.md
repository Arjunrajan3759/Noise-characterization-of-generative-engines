# SPEC.md

Noise-characterization harness for LLM "generative engines".

```
spec_version: 1.0.0-rc3
status: RELEASE CANDIDATE. All decisions are locked. Becomes 1.0.0 when the spec-freeze gate (section 11.2) passes.
```

Items marked **Locked** are decisions fixed in this version. Changing one requires a version bump (section 12).
Measured results are data, not spec: they live in `docs/spike-results.md` (section 11).
Codex must treat this file as read-only (see AGENTS.md).

---

## 1. Purpose and claim scope

The harness measures how **stable** and how **accurate** a model's cited sources and answers are when the same
query is run many times over a fixed, closed, fictional corpus that contains ambiguity.

It is a proxy for generative-engine noise. It is not a measurement of real search-grounded engines.

**Allowed claims** (must be stated with the scope next to any chart):
- "On this closed fictional corpus, with these quantized or hosted models and this setup, model X had consistency C
  (95% CI ...) and accuracy A (95% CI ...)."
- "The T = 0 noise floor on this setup was ..."
- "A and B differ detectably / do not differ detectably."

**Disallowed claims:**
- Any claim about real-world GEO performance, real search engines, or "which model is best".
- Any ranking whose paired-difference interval includes zero.
- Any claim about a model's intrinsic behavior independent of quantization, runtime, or hosting.

## 2. Definitions

- **Corpus**: a fixed set of fictional documents, each with a unique ID (`D01`, `D02`, ...).
- **Query**: a question answerable from the corpus. Each has a class (U, D, or C) and gold labels.
- **Run**: one model response to one query under one condition. Identified by `run_idx` (0-based).
- **Condition**: a named sampling configuration (`primary`, `floor`).
- **Citation**: a document ID listed in the model's `cited_doc_ids`.
- **Cited set**: the unordered set of cited IDs for a run.
- **Gold set**: the document IDs that validly support the correct answer to a query.
- **Modal set** of a query: the most frequent cited set across that query's runs (tie-break in section 7, M1).
- **Parsed run**: a run whose output was parsed into the required JSON schema.
- **Arm**: `local` (own hardware, quantized weights) or `hosted` (provider API).

## 3. Task protocol

### 3.1 Prompt layout
1. System instruction (fixed text, hashed as `template_hash`).
2. Corpus, rendered in fixed order, each document as:
   `[DOC id=D07 | title=... | effective_date=YYYY-MM-DD | status=current|superseded|draft]` then the body.
3. Query last. This keeps the corpus as a stable prefix so prompt caching can reuse it.

The instruction states: answer using only the provided documents; cite the supporting document IDs; if the answer is
not in the documents, say so and cite nothing; return only the JSON object below, with every ID as a quoted string.
The instruction text must not contain any ID that exists in the corpus (see 3.2).

### 3.2 Required output schema
```json
{"answer": "<string>", "cited_doc_ids": ["<id>", "<id>"]}
```
`cited_doc_ids` is ordered by the model's own judgment of importance. 0 to 5 entries.

**Locked:** the prompt must never show a real corpus ID as an example. A model that copies an example ID would produce a valid
citation that looks identical to a genuine one, and would appear stable while measuring nothing. Examples use placeholders such as
`<id>`; a copied placeholder is then classified `invalid_doc_id`. The corpus validator and `harness doctor` fail if the system
instruction contains any corpus document ID as a whole token.

### 3.3 Output mode
**Locked:** primary mode is **unconstrained** (the model is instructed to return JSON but decoding is not
grammar-constrained). Reason: it measures natural reliability, and format failure is itself a reported result.
A grammar-constrained ablation is out of scope for v1.0.0.

### 3.4 Parsing (deterministic, versioned by `parser_version`)
1. Level 1: `json.loads` on the full trimmed text.
2. Level 2: extract the first top-level `{...}` span by brace matching, then `json.loads`.
3. Otherwise: `format_fail`.

The level that succeeded is stored as `parse_level`. A parsed object must contain `answer` (string) and
`cited_doc_ids` (list of strings), else `format_fail`. Doc IDs are canonicalized by trimming whitespace and uppercasing.
No other repair is allowed.

### 3.5 Reasoning handling
- Where the runtime returns reasoning separately, store it separately. Token accounting follows M3.
- Otherwise strip it using a per-model delimiter configured in YAML and recorded.
- Thinking is disabled where the model supports it (e.g. Qwen3), and set to the lowest effort where it cannot be disabled
  (e.g. gpt-oss). The setting is recorded per run. Admission check S6 (section 11) confirms the runtime separates reasoning correctly.

## 4. Corpus and queries

- **Domain:** invented (fictional company, products, policies). No real facts, so pretraining cannot supply answers.
- **Size:** 24 documents, 120 to 250 words each, total at most 5,500 words. Admission check S2 verifies no truncation.
- **Document types:** spec sheets, changelogs, FAQs, policy memos.
- **Queries:** 12 total, 4 per class:
  - **U (unambiguous):** exactly one gold document.
  - **D (near-duplicate):** two or more documents give the same correct answer in different wording. Gold set is all of them.
  - **C (conflict):** documents disagree. The gold document is the one with `status=current` and the latest
    `effective_date`. Superseded documents are decoys.
- **Gold file:** `gold/queries.yaml` holds, per query: `id`, `class`, `text`, `gold_doc_ids`,
  `must_match` (regexes the answer must contain), `must_not_match` (regexes for decoy values).
- **Authoring rules:**
  - Gold labels are written at corpus authoring time, before any model sees the corpus.
  - If possible, a second person sanity-checks gold labels.
  - The corpus is tuned on the calibration model (Liquid 1.2B) only.
- **Corpus freeze rule:** once the git tag `corpus-freeze` exists, `corpus/`, `queries/`, and `gold/` are never edited.
  A change creates a new corpus version and invalidates earlier data.
- **Noise-presence requirement (corpus acceptance check S3):** on the calibration model at the primary condition, at least 3 of 12
  queries must show 2 or more distinct cited sets across 20 runs. Otherwise the corpus is too easy and must be revised before
  the `corpus-freeze` tag.

## 5. Experimental design

### 5.1 Conditions
| Condition | Temperature | top_p | Runs per query | Purpose |
|---|---|---|---|---|
| `primary` | 0.7 | 0.95 | 20 | Main stability and accuracy measurement |
| `floor` | 0.0 | 1.0 | 10 | Noise floor: implementation and hardware nondeterminism |

**Locked:** `top_k = 0` (disabled), `min_p = 0.0`, `repeat_penalty = 1.0` where the backend accepts them. Where it does not,
runtime defaults are used and recorded with `sampling_unverified = true`.

**Locked:** run counts are 20 and 10. If the Phase 3 pilot shows these are infeasible, the minimum allowed is 10 and 5,
changed only through a spec version bump before the full run.

### 5.2 Token limits
- Non-reasoning models: `max_tokens = 512`.
- Reasoning-capable models: `max_tokens = 2048`, reasoning tokens included.
- A response with `finish_reason = length` is flagged `truncated = 1` and classified `format_fail` if unparsable.

### 5.3 Seeds
`seed = int(sha256(f"{base_seed}|{model_id}|{query_id}|{condition}|{run_idx}").hexdigest()[:8], 16) % 2**31`
with `base_seed = 20260101` (locked; also `order_seed = 20260102` and `bootstrap_seed = 20260101`). Seeds are never reused across runs within a condition. Whether a backend honors
`seed` is determined by check S7 and recorded as `seed_honored`.

### 5.4 Context and caching
- `num_ctx` is set explicitly to at least prompt tokens plus `max_tokens`, and recorded.
- Prompt caching is **on** for local runs, recorded as `prompt_cache = true`. Check S8 (section 11) compares cached and uncached runs
  at `floor`.
- **Canaries:** before each model's batch the harness runs two canary questions at `floor`: a **head canary** whose answer appears
  only in the first document and a **tail canary** whose answer appears only in the last document. Outcomes:
  - tail passes: gate passes.
  - head passes and tail fails: context truncation is likely. The model's batch is aborted.
  - both fail: the model may be too weak to answer, so truncation cannot be tested. The batch proceeds, flagged
    `canary_inconclusive`, and the flag is reported with the results.
  Canary results are a model-level gate stored in `canaries`, not a run status. The runtime-reported `prompt_tokens` is recorded on
  every run as an additional truncation signal.
  Canaries are defined in `gold/canaries.yaml`. The corpus validator checks that each canary fact appears only in its target
  document (the first document for head, the last for tail).
  A canary **passes** if every `must_match` regex matches the model's raw response text, whether or not the response is valid JSON
  and whatever it cites. Canaries test whether the model can see the fact, not whether it follows the output format.

### 5.5 Execution policy
| Setting | Local arm | Hosted arm |
|---|---|---|
| Concurrency | 1 | 1 |
| Requests per minute cap | none | 30 (75% of the observed 40 RPM free-tier limit) |
| Request timeout | 600 s | 120 s |
| Retries on 429 / 5xx / timeout / connection error | 6 | 6 |
| Backoff | base 2 s, factor 2, jitter ±25% | same |

### 5.6 Run order
- Jobs are shuffled with a seeded RNG (`order_seed` in config, logged).
- **Hosted arm:** interleaved across models and queries.
- **Local arm:** one model loaded at a time, so models run sequentially (documented limitation); within a model, queries and
  runs are interleaved. Start and end timestamps are stored on every run so time effects can be inspected.

### 5.7 Model roster
- **Local arm:** `liquid-1.2b` (calibration and baseline), `qwen3-14b`, `gpt-oss-20b`, `phi-4`, `gemma-3-12b-it`.
- **Calibration model status (locked):** the corpus is tuned on `liquid-1.2b`, which biases that model's results. It is reported,
  labeled as the calibration model, and excluded from the Pareto line, the highlighted quadrant, and any cross-model ranking.
- **Quantization:** one quant level (locked: Q4_K_M GGUF) for all GGUF models. gpt-oss uses its distributed format.
  The exact file and its sha256 are recorded.
- **Hosted arm:** 4 to 6 models, listed in `configs/hosted_models.yaml` **before the first hosted run**. Selection criteria:
  available on the author's key on that date; instruction-tuned; non-reasoning or reasoning-controllable; prefer overlap with
  the local roster when the catalog offers it. **No swapping models after seeing results**, except a documented failure to
  load or run (hardware or availability), logged in the change log.
- If a hosted model also exists in the local roster, both are run and reported as a paired comparison of serving stack.

## 6. Run status classes

Each run receives exactly one status, evaluated in this order:

1. `infra_fail`: timeout, 429, 5xx, or connection error after all retries. Stored in `runs.transport_status`.
2. `format_fail`: output could not be parsed into the schema (section 3.4), including truncated unparsable output.
3. `invalid_doc_id`: parsed, but at least one cited ID is not in the corpus.
4. `ok`: parsed and all cited IDs exist.

Handling:
- `infra_fail` runs are excluded from quality metrics and reported only as availability (M9). A model-query cell with more than
  25% `infra_fail` runs is marked incomplete and excluded from plots, with a note.
- `format_fail` runs count in denominators and never match any set.
- `invalid_doc_id` runs keep their raw cited set (including the invalid ID) in consistency and accuracy.
- Nothing is discarded. Every run, every attempt, and every raw output is stored.

## 7. Metrics

Notation: for a model and condition, queries `q = 1..12`, non-`infra_fail` runs `r = 1..R_q`.

**M1. Consistency score (headline y-axis).**
`C_q = (# runs whose cited set equals the modal set S*_q) / R_q`, where `S*_q` is the most frequent cited set among parsed runs.
Tie-break: the set whose sorted ID list is lexicographically smallest. `format_fail` runs count in `R_q` and never match.
Model score `C = 100 * mean_q C_q`. If every run of a query fails, `S*_q` is undefined and `C_q = 0`.

**M2. Accuracy (headline gate and second chart).**
Per run, `fact_correct = 1` if every `must_match` regex matches the answer (case-insensitive) and no `must_not_match` regex does,
else 0. `format_fail` runs score 0. Model accuracy `A = mean_q mean_r fact_correct`.
Supporting: per-run source precision, recall, and F1 of the cited set against the gold set, averaged the same way.
An empty cited set scores precision 0, recall 0, F1 0 (every v1.0.0 query has a non-empty gold set).

**M3. Generated tokens per run (x-axis).**
`G = mean(completion_tokens)` as reported by the backend, where `completion_tokens` counts every generated token including any
reasoning tokens (the OpenAI-compatible convention). `reasoning_tokens`, when the backend reports a breakdown, is stored for
information; it is a subset of `completion_tokens` and is never added to it. The prompt is a fixed corpus by design, so
`prompt_tokens` is reported separately and excluded from `G`. Check S6 verifies the convention per backend.

**Supporting metrics**
- **M4. Pairwise Jaccard:** mean Jaccard similarity of cited sets over all pairs of **parsed** runs (status `ok` or `invalid_doc_id`)
  per query, then mean over queries. Two empty sets have Jaccard 1.0. A query with fewer than 2 parsed runs is excluded and the
  exclusion count is reported.
- **M5. Rank-biased overlap:** truncated RBO with `p = 0.9` on ordered cited lists, over pairs of parsed runs, then mean per query
  and over queries. For lists `a` and `b` with `d = max(len(a), len(b))`: `A_k = |a[:k] ∩ b[:k]| / k` and
  `RBO = (1 - p) * sum_{k=1..d} p^(k-1) * A_k`. Two empty lists score 1.0; one empty list scores 0.0.
- **M6. Answer similarity:** mean pairwise cosine similarity of answer embeddings
  (`sentence-transformers/all-MiniLM-L6-v2`, pinned revision; CPU), over parsed runs per query, then mean over queries.
  Skipped, and reported as skipped, if the optional embedding extra is not installed.
- **M7. Format compliance:** share of runs per status, plus the distribution of `parse_level`.
- **M8. Invalid doc-ID rate:** share of runs with status `invalid_doc_id`.
- **M9. Availability (hosted arm):** share of attempted runs that are not `infra_fail`.
- **M10. Between-query share of variance (ICC(1)):** one-way random-effects ANOVA on `x_qr = Jaccard(cited set of run r, S*_q)`
  with queries as groups, using unequal-group-size ICC(1): `ICC = (MSB - MSW) / (MSB + (k0 - 1) * MSW)` where `k0` is the adjusted mean
  group size `(N - sum(n_g^2)/N) / (G - 1)`. Undefined cases (fewer than 2 groups, or `MSB + (k0-1)*MSW = 0`) are reported as `null`.
  Interprets whether noise is a property of the model or of the query.
- **M11. Consistency by query class:** `C` computed separately for U, D, and C queries.
- **M12. Speed (local arm):** mean of `latency_ms / 1000` per run, and mean of `completion_tokens / latency seconds` per run. Latency
  includes prompt processing (reduced by prompt caching). Not comparable across arms.
- **M13. Noise floor (`floor` condition):** (a) share of `floor` runs whose answer text differs from the modal answer text
  for that query; (b) share whose cited set differs from the modal set. Both are computed over parsed runs, with answer text compared
  exactly after trimming whitespace, and averaged over queries.

Deferred (not in v1.0.0): position bias via shuffled document order; grammar-constrained decoding; additional corpora.

## 8. Statistics

- **Resampling unit:** the query. Two-stage cluster bootstrap: resample queries with replacement, then runs within each sampled query.
  `B = 10,000`, percentile 95% intervals, `bootstrap_seed = 20260101` (logged).
- **Model comparison:** paired cluster bootstrap on per-query differences (same queries for every model). A difference is
  "detectable" only if the 95% interval of the difference excludes 0. Otherwise report "no detectable difference".
- **Known limit:** with 12 queries the intervals are coarse, because the query count drives their width, not the run count.
  This must be stated in the write-up.
- **Intervals on both axes** are required for every plotted point (consistency and generated tokens).
- All other intervals in this spec (M1 to M13) use the same procedure.

## 9. Figures

All figures are generated by `make figures` from the stored data, with `spec_version` and a data hash in the footer.

- **Fig 1 (hero):** scatter of consistency (y) against generated tokens per run (x, log scale), error bars on both axes,
  marker shape by arm.
  - Models with accuracy below `A_min` are shown but ineligible for the highlighted quadrant and the Pareto line.
  - **Locked** (changeable only before the first non-calibration run, and then only via the change log in section 12):
    `A_min = 0.50`, quadrant thresholds `C_min = 70` and `G_max = 400`.
  - The Pareto line is drawn only if at least 8 eligible points exist.
  - The calibration model is drawn with a hollow marker and a label, and is never eligible (section 5.7).
  - The chart format is inspired by Artificial Analysis. Use original branding and colors.
- **Fig 2:** accuracy against consistency.
- **Fig 3:** noise floor (M13) per model.
- **Fig 4 (optional):** consistency by query class (M11).

## 10. Provenance

Every stored run records the fields listed in AGENTS.md (section "Reproducibility"). `ARCH.md` defines where they live.

## 11. Gates and checks

Measured results are data, not spec. They are recorded in `docs/spike-results.md`, so recording a result never changes this file.

### 11.1 Checks

| ID | Check | Pass criterion | Scope |
|---|---|---|---|
| S1 | Hardware feasibility | Model loads with at least 2 GB of RAM to spare; generated tokens per second and prompt-processing time are recorded | Per local model |
| S2 | Truncation canaries | Head and tail canaries behave as in section 5.4 (pass, or documented as `canary_inconclusive`) | Per model |
| S3 | Noise presence | At least 3 of 12 queries show 2 or more distinct cited sets in 20 primary runs (section 4) | Corpus, on the calibration model |
| S4 | Determinism at `floor` | Record whether two identical `floor` requests produce identical output. Either result is acceptable but must be documented | Per backend |
| S5 | Format compliance probe | Record the share of valid JSON in 10 probe runs. 0 of 10 flags the model `protocol_incompatible`; it is still reported, not dropped | Per model |
| S6 | Reasoning separation | Reasoning text never appears in `answer`, and `completion_tokens` is confirmed to include reasoning tokens (so `G` is not double-counted). A failure must be fixed in config or runtime; if it cannot be, the model is replaced under section 5.7 | Per model |
| S7 | Seed honored | Record whether a changed seed changes output at T > 0 (`seed_honored`) | Per backend |
| S8 | Prompt-cache equivalence | Compare cached and uncached `floor` outputs on 5 probe queries. If they differ, caching stays on and the difference is reported in the limitations | Per backend |

### 11.2 Spec-freeze gate (becomes 1.0.0)
All of the following, with results recorded in `docs/spike-results.md`:
- S1, S2 on the calibration model; S4, S7, S8 on the local backend.
- Every **Locked** item reviewed by the author.
- Licenses chosen (Appendix A) and committed as `LICENSE` files.
Then bump `spec_version` to `1.0.0` and create the git tag `spec-1.0.0`.

### 11.3 Corpus acceptance gate (before the `corpus-freeze` tag)
- S3 passes on the calibration model.
- Gold labels checked against the documents, by a second person if possible.
- The corpus is entirely fictional and within the word budget (section 4).

### 11.4 Admission gate (before a model's first full run)
- Per model: S1 (local only), S2, S5, S6. Per backend, once: S4, S7, S8.
- A model that cannot be admitted is replaced under the rule in section 5.7 and the replacement is logged in section 12.
- Hosted arm only: `configs/hosted_models.yaml` committed before the first hosted run.

### 11.5 Author actions (not checks)
- Read each model's license (they differ; some are custom) and confirm that evaluating and publishing results is permitted.
- Read the hosted provider's terms, including any clause on publishing benchmark results.

## 12. Change control

- Versioning: `MAJOR.MINOR.PATCH`. Before freeze, any change is allowed. After freeze:
  - PATCH: wording only, no effect on data.
  - MINOR: adds a metric or figure that does not alter existing definitions. Existing data stays valid.
  - MAJOR: changes any definition, condition, corpus, or model roster. Earlier data is tagged with its `spec_version` and not mixed.
- Every change is logged below with date and reason. Data rows carry `spec_version`.

| Date | Version | Change | Reason |
|---|---|---|---|
| 2026-12-05 | 0.1.0-draft | Initial draft | |
| 2026-12-05 | 1.0.0-rc1 | Locked all default decisions; split section 11 into freeze, corpus-acceptance, and admission gates; moved measured results to `docs/spike-results.md`; added head and tail canaries; fixed the calibration model's reporting status; clarified undefined cases in M1 and M2; added Appendix A | Author asked to finalize. Defaults accepted as written. Review found that results cannot live in a frozen spec, that S3 is a corpus check rather than a spec check, and that a single canary confounds truncation with model weakness |
| 2026-12-05 | 1.0.0-rc2 | Fixed M3 so reasoning tokens are not double-counted; pinned formulas for M4, M5, M10, M12, M13; defined canary file; no change to measured quantities beyond M3 | Pre-implementation review found a double-counting risk and under-specified formulas that an implementer would otherwise guess |
| 2026-12-06 | 1.0.0-rc3 | System-instruction example uses placeholders instead of corpus IDs, with a validator check; canary pass criterion ignores JSON validity | First real-model smoke test: the model copied the example IDs (D07, D12) across unrelated queries, and both canaries failed despite correct answers because the output was invalid JSON |

## 13. Publication commitments

- Every chart is accompanied by the scope statement from section 1.
- If the result is boring (no detectable differences, tight intervals), it is published as a finding, with the harness as the contribution.
- The write-up includes a threats-to-validity list covering at least: CPU-only quantized inference; a small, author-written corpus
  and query set; 12 queries; a corpus tuned on the calibration model (which biases that model's results); a closed-corpus proxy instead of real engines; hosted-arm serving effects that cannot be separated
  from model effects (except where paired with a local run of the same model); sequential local runs that cannot be interleaved.
- All code, configs, corpus, gold labels, and raw run data are published or reproducible by one documented command.

## 14. Non-goals (v1.0.0)

Real search-grounded engines; content optimization or rewriting strategies; a web UI; a hosted leaderboard; LLM-as-judge scoring;
multi-turn conversations; any claim about production GEO.

---

## Appendix A. Locked values

| Item | Value |
|---|---|
| `base_seed`, `order_seed`, `bootstrap_seed` | 20260101, 20260102, 20260101 |
| Bootstrap resamples `B` | 10,000 |
| `primary` condition | T 0.7, top_p 0.95, 20 runs per query |
| `floor` condition | T 0.0, top_p 1.0, 10 runs per query |
| Other sampling | `top_k` 0, `min_p` 0.0, `repeat_penalty` 1.0 where accepted |
| Output mode | Unconstrained JSON |
| `max_tokens` | 512 (non-reasoning), 2048 (reasoning-capable) |
| Corpus | 24 documents, 120 to 250 words each, at most 5,500 words total |
| Queries | 12 (4 U, 4 D, 4 C) |
| Quantization | Q4_K_M GGUF (gpt-oss in its distributed format) |
| Local execution | Concurrency 1, timeout 600 s, 6 retries, backoff base 2 s, factor 2, jitter ±25% |
| Hosted execution | Concurrency 1, 30 requests per minute, timeout 120 s, 6 retries, same backoff |
| Incomplete-cell rule | More than 25% `infra_fail` runs in a model-query cell |
| Figure thresholds | `A_min` 0.50, `C_min` 70, `G_max` 400, Pareto line needs at least 8 eligible points |
| Embedding model (M6) | `sentence-transformers/all-MiniLM-L6-v2`, pinned revision |
| Licenses | Code MIT; corpus, queries, gold CC BY 4.0 |
| Minimum run counts if the pilot forces a cut | 10 primary, 5 floor, via a version bump before the full run |
