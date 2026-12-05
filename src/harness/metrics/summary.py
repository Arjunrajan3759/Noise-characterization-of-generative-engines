"""All per-query metrics over plain stored-data structures."""

from collections import Counter
from collections.abc import Sequence
from itertools import combinations
from statistics import mean

from harness.corpus import Gold
from harness.metrics.answers import Embedder, accuracy_query, answer_similarity
from harness.metrics.sources import (
    Run,
    cited_set,
    consistency_query,
    modal_set,
    pairwise_jaccard,
    parsed,
    quality,
    rbo,
    source_scores,
)


def average(values: Sequence[float | None]) -> float | None:
    present = [value for value in values if value is not None]
    return mean(present) if present else None


def generated_tokens(runs: Sequence[Run]) -> float | None:
    return average([run.get("completion_tokens") for run in quality(runs)])


def noise_floor(runs: Sequence[Run]) -> tuple[float | None, float | None]:
    valid = parsed(runs)
    if not valid:
        return None, None
    answers = Counter(run["answer"].strip() for run in valid)
    modal_answer = min(answers, key=lambda text: (-answers[text], text))
    modal = modal_set(valid)
    return (
        mean(run["answer"].strip() != modal_answer for run in valid),
        mean(cited_set(run) != modal for run in valid),
    )


def query_summary(
    runs: Sequence[Run], gold: Gold, embedder: Embedder | None = None
) -> dict[str, float | None]:
    valid = parsed(runs)
    quality_runs = quality(runs)
    scores = [
        source_scores(run.get("cited_doc_ids") or [], gold.gold_doc_ids)
        if run["status"] != "format_fail"
        else (0.0, 0.0, 0.0)
        for run in quality_runs
    ]
    floor_answer, floor_cited = noise_floor(runs)
    summary: dict[str, float | None] = {
        "C": 100 * consistency_query(runs),
        "A": accuracy_query(runs, gold),
        "G": generated_tokens(runs),
        "source_precision": average([score[0] for score in scores]),
        "source_recall": average([score[1] for score in scores]),
        "source_f1": average([score[2] for score in scores]),
        "pairwise_jaccard": pairwise_jaccard([cited_set(run) for run in valid]),
        "rbo": average(
            [rbo(a["cited_doc_ids"], b["cited_doc_ids"]) for a, b in combinations(valid, 2)]
        ),
        "answer_similarity": answer_similarity(runs, embedder),
        "format_compliance": len(valid) / len(quality_runs) if quality_runs else None,
        "invalid_doc_rate": sum(run["status"] == "invalid_doc_id" for run in quality_runs)
        / len(quality_runs)
        if quality_runs
        else None,
        "availability": len(quality_runs) / len(runs) if runs else None,
        "seconds_per_run": average(
            [run["latency_ms"] / 1000 for run in quality_runs if run.get("latency_ms") is not None]
        ),
        "tokens_per_second": average(
            [
                run["completion_tokens"] / (run["latency_ms"] / 1000)
                for run in quality_runs
                if run.get("latency_ms", 0) and run.get("completion_tokens") is not None
            ]
        ),
        "floor_answer": floor_answer,
        "floor_cited": floor_cited,
        "prompt_tokens": average([run.get("prompt_tokens") for run in quality_runs]),
        "reasoning_tokens": average([run.get("reasoning_tokens") for run in quality_runs]),
    }
    for level in (1, 2):
        summary[f"parse_level_{level}"] = (
            sum(run.get("parse_level") == level for run in valid) / len(valid) if valid else None
        )
    return summary
