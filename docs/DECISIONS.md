# Implementation decisions

The root `SPEC.md`, `ARCH.md`, and `AGENTS.md` (rc2) govern this implementation.

Configuration rejects unknown fields and requires all experiment settings explicitly. Optional model fields use only the defaults stated by ARCH (including send_extras by arm); unspecified runtime identity is recorded as unverified rather than guessed. Hardware discovery is best effort and reports null for unavailable probes.

The existing schema has one raw output column. `runs.raw_response` preserves the extracted model output verbatim before parsing, `raw_reasoning` holds separately exposed reasoning, and the successful attempt's detail preserves the complete HTTP response body verbatim. This retains the provider JSON without changing the normative schema. Canary results remain exclusively in the canary table, while retry observations are logged for every request.

The synthetic quick command allows a dirty tree and records that choice in provenance, because the demo must work during development. Ordinary run commands require explicit `--allow-dirty`. Execution is serial (concurrency 1); the config rejects higher concurrency rather than silently ignoring it. Quick-generated figures are ignored by git so they do not make the second demo run dirty.

Parsing applies exactly the two-stage algorithm in SPEC 3.4, with only whitespace trimming and uppercasing for citation canonicalization. URLs are not converted into document IDs. M4/M5/M6 exclude queries with fewer than two parsed runs. Missing token or latency fields stay missing and are excluded from the corresponding average rather than imputed as zero. M13 answer ties use lexicographic order after trimming; no-parsed-run cells are undefined. M10 assigns format failures a Jaccard value of zero while excluding infrastructure failures.

No pinned embedding revision or cached artifact is supplied. M6 therefore reports skipped by default, even if an optional library happens to be installed. The Embedder protocol supports an explicitly supplied, pinned local embedder; the lazy fastembed factory accepts only an explicit local artifact path and forbids downloads. No dependency or embed extra is added.

Analysis retains every stored row but selects the highest retry round per logical run. A missing query/run or more than 25% infrastructure failures marks its model-condition point incomplete and excludes that point from figures. Telemetry and availability are pooled run-level means/rates; quality metrics specified as query means retain that weighting. Supporting pairwise exclusions and missing-token counts are exported. Bootstrap percentile bounds are drawn at their actual endpoints even when the observed estimate lies outside the interval. The categorical class axis has no sampling uncertainty.

The serial scheduler uses seeded per-model shuffles, hosted round-robin interleaving, and contiguous local-model batches. Probe-noise resumes the configured run grid and reports primary distinct parsed citation sets rather than creating a second undocumented sampling policy. The synthetic demo deliberately uses reduced runs and bootstrap draws; the real experiment config retains all locked Appendix A values.

Paths are serialized with forward slashes before canonical config hashing, so identical relative YAML paths hash identically across operating systems. The planner detects seed collisions and refuses to execute rather than silently changing the locked derivation formula or reusing a seed. A server response that echoes the configured credential is refused before storage; metadata responses that echo it are treated as unavailable.
