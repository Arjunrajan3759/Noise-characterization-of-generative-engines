"""Source-set and source-order metrics, including precise rc2 edge cases."""

from collections import Counter
from collections.abc import Sequence
from itertools import combinations
from statistics import mean
from typing import Any

Run = dict[str, Any]


def parsed(runs: Sequence[Run]) -> list[Run]:
    return [run for run in runs if run["status"] in ("ok", "invalid_doc_id")]


def quality(runs: Sequence[Run]) -> list[Run]:
    return [run for run in runs if run["status"] != "infra_fail"]


def cited_set(run: Run) -> tuple[str, ...]:
    return tuple(sorted(set(run.get("cited_doc_ids") or [])))


def modal_set(runs: Sequence[Run]) -> tuple[str, ...] | None:
    counts = Counter(cited_set(run) for run in parsed(runs))
    return min(counts, key=lambda value: (-counts[value], value)) if counts else None


def consistency_query(runs: Sequence[Run]) -> float:
    valid = quality(runs)
    modal = modal_set(valid)
    if not valid or modal is None:
        return 0.0
    return sum(cited_set(run) == modal for run in parsed(valid)) / len(valid)


def consistency(parsed_runs_by_query: dict[str, list[Run]]) -> dict[str, float]:
    return {query: consistency_query(runs) for query, runs in parsed_runs_by_query.items()}


def jaccard(a: Sequence[str], b: Sequence[str]) -> float:
    union = set(a) | set(b)
    return len(set(a) & set(b)) / len(union) if union else 1.0


def pairwise_jaccard(sets: Sequence[Sequence[str]]) -> float | None:
    values = [jaccard(a, b) for a, b in combinations(sets, 2)]
    return mean(values) if values else None


def rbo(list_a: Sequence[str], list_b: Sequence[str], p: float = 0.9) -> float:
    if not 0 < p < 1:
        raise ValueError("RBO p must be between 0 and 1")
    if not list_a and not list_b:
        return 1.0
    return (1 - p) * sum(
        p ** (k - 1) * len(set(list_a[:k]) & set(list_b[:k])) / k
        for k in range(1, max(len(list_a), len(list_b)) + 1)
    )


def source_scores(cited: Sequence[str], gold: Sequence[str]) -> tuple[float, float, float]:
    overlap = len(set(cited) & set(gold))
    precision = overlap / len(set(cited)) if cited else 0.0
    recall = overlap / len(set(gold)) if gold else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return precision, recall, f1
