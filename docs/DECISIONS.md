# Implementation decisions

The author supplied the normative rc2 documents as `docs/SPEC_updated.md`, `docs/ARCH_updated.md`, and `docs/AGENTS_updated.md`. These govern this implementation; the older root copies remain unchanged as requested. The version guard reads `docs/SPEC_updated.md` when present, otherwise `SPEC.md`, relative to the repository root. Config paths are relative to that root, not the config file directory, matching ARCH section 14 examples.

Configuration rejects unknown fields and requires all experiment settings explicitly. Optional model fields use only the defaults stated by ARCH (including send_extras by arm); unspecified runtime identity is recorded as unverified rather than guessed. Hardware discovery is best effort and reports null for unavailable probes.

The existing schema has one raw output column. `runs.raw_response` preserves the extracted model output verbatim before parsing, `raw_reasoning` holds separately exposed reasoning, and the successful attempt's detail preserves the complete HTTP response body verbatim. This retains the provider JSON without changing the normative schema. Canary results remain exclusively in the canary table, while retry observations are logged for every request.

The synthetic quick command allows a dirty tree and records that choice in provenance, because the demo must work during development. Ordinary run commands require explicit `--allow-dirty`. Execution is serial (concurrency 1); the config rejects higher concurrency rather than silently ignoring it. Quick-generated figures are ignored by git so they do not make the second demo run dirty.

Parsing applies exactly the two-stage algorithm in SPEC 3.4, with only whitespace trimming and uppercasing for citation canonicalization. URLs are not converted into document IDs. M4/M5/M6 exclude queries with fewer than two parsed runs. Missing token or latency fields stay missing and are excluded from the corresponding average rather than imputed as zero. M13 answer ties use lexicographic order after trimming; no-parsed-run cells are undefined. M10 assigns format failures a Jaccard value of zero while excluding infrastructure failures.

No pinned embedding revision or cached artifact is supplied. M6 therefore reports skipped by default, even if an optional library happens to be installed. The Embedder protocol supports an explicitly supplied, pinned local embedder; the lazy fastembed factory accepts only an explicit local artifact path and forbids downloads. No dependency or embed extra is added.
