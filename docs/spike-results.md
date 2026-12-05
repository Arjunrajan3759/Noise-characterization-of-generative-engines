# docs/spike-results.md

Measured results for the checks in SPEC.md section 11. This file is data: update it freely, and never edit SPEC.md to record a result.
Record the **raw evidence** (exact command, relevant output, date) next to every verdict, not just pass or fail.

```
spec_version this file applies to: 1.0.0-rc1
last updated: (fill in)
```

## Gate status

| Gate | Status | Date | Notes |
|---|---|---|---|
| 11.2 Spec freeze (tag `spec-1.0.0`) | not started | | |
| 11.3 Corpus acceptance (tag `corpus-freeze`) | not started | | |

## Environment (fill in once; copy into each entry if it changes)

| Item | Value |
|---|---|
| CPU / cores / threads | |
| Total RAM | |
| OS | |
| Runtime and version (llama.cpp server, Ollama, ...) | |
| Runtime launch flags (context size, threads, caching) | |

## Per-backend checks (S4, S7, S8)

| Backend | S4 floor determinism (identical output? y/n) | S7 seed honored (y/n) | S8 cache equivalence (y/n, note differences) | Evidence |
|---|---|---|---|---|
| local (runtime: ) | | | | |
| hosted (provider: ) | | | | |

## Per-model checks (S1, S2, S5, S6)

| Model | File sha256 / provider string | S1 RAM spare (GB) | S1 gen tok/s | S1 prompt-processing s | S2 head canary | S2 tail canary | S5 valid JSON /10 | S6 reasoning separated | Admitted? | Evidence |
|---|---|---|---|---|---|---|---|---|---|---|
| liquid-1.2b | | | | | | | | n/a | | |
| qwen3-14b | | | | | | | | | | |
| gpt-oss-20b | | | | | | | | | | |
| phi-4 | | | | | | | | | | |
| gemma-3-12b-it | | | | | | | | | | |

## Corpus acceptance (S3), calibration model only

| Date | Corpus revision | Queries with 2+ distinct cited sets (of 12) | Pass (need 3+)? | Corpus changes made | Evidence |
|---|---|---|---|---|---|
| | | | | | |

## Author actions (SPEC 11.5)

| Item | Done (date) | Link or note |
|---|---|---|
| Model licenses read (one line per model) | | |
| Provider terms read, including benchmark-publication clauses | | |
| LICENSE files committed (code MIT, data CC BY 4.0) | | |
