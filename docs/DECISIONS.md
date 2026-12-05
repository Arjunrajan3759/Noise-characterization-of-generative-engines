# Implementation decisions

The author supplied the normative rc2 documents as `docs/SPEC_updated.md`, `docs/ARCH_updated.md`, and `docs/AGENTS_updated.md`. These govern this implementation; the older root copies remain unchanged as requested. The version guard reads `docs/SPEC_updated.md` when present, otherwise `SPEC.md`, relative to the repository root. Config paths are relative to that root, not the config file directory, matching ARCH section 14 examples.

Configuration rejects unknown fields and requires all experiment settings explicitly. Optional model fields use only the defaults stated by ARCH (including send_extras by arm); unspecified runtime identity is recorded as unverified rather than guessed. Hardware discovery is best effort and reports null for unavailable probes.
