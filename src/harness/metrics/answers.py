"""Answer correctness and optional offline embedding similarity."""

import re
from collections.abc import Sequence
from itertools import combinations
from pathlib import Path
from statistics import mean
from typing import Protocol

import numpy as np

from harness.corpus import Gold
from harness.metrics.sources import Run, parsed, quality


def fact_correct(run: Run, gold: Gold) -> float:
    if run["status"] not in ("ok", "invalid_doc_id"):
        return 0.0
    answer = run["answer"]
    return float(
        all(re.search(pattern, answer, re.IGNORECASE) for pattern in gold.must_match)
        and not any(re.search(pattern, answer, re.IGNORECASE) for pattern in gold.must_not_match)
    )


def accuracy_query(runs: Sequence[Run], gold: Gold) -> float:
    values = [fact_correct(run, gold) for run in quality(runs)]
    return mean(values) if values else 0.0


def accuracy(parsed_runs_by_query: dict[str, list[Run]], gold: dict[str, Gold]) -> dict[str, float]:
    return {
        query: accuracy_query(runs, gold[query]) for query, runs in parsed_runs_by_query.items()
    }


class Embedder(Protocol):
    def embed(self, texts: Sequence[str]) -> Sequence[Sequence[float]]: ...


def optional_embedder(pinned_cache: Path | None = None) -> Embedder | None:
    # Only an explicitly supplied, pinned local artifact may be loaded.
    if pinned_cache is None:
        return None
    try:
        from fastembed import TextEmbedding
    except ImportError:
        return None
    return TextEmbedding(
        model_name="sentence-transformers/all-MiniLM-L6-v2",
        specific_model_path=str(pinned_cache),
        local_files_only=True,
    )


def answer_similarity(runs: Sequence[Run], embedder: Embedder | None = None) -> float | None:
    engine = embedder if embedder is not None else optional_embedder()
    valid = parsed(runs)
    if engine is None or len(valid) < 2:
        return None
    vectors = list(engine.embed([run["answer"] for run in valid]))
    values = []
    for a, b in combinations(vectors, 2):
        left, right = np.asarray(a, dtype=float), np.asarray(b, dtype=float)
        norm = float(np.linalg.norm(left) * np.linalg.norm(right))
        values.append(float(np.dot(left, right) / norm) if norm else 0.0)
    return mean(values)
