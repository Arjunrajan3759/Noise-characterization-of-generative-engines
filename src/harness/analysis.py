"""Deterministic export tables and query-cluster confidence intervals."""

import json
from collections import Counter
from collections.abc import Sequence
from itertools import combinations
from pathlib import Path
from typing import Any

import pandas as pd

from harness.analysis_frames import analysis_frame
from harness.config import ExperimentConfig, canonical_json, config_hash, digest
from harness.corpus import Corpus
from harness.metrics.answers import fact_correct
from harness.metrics.sources import Run, cited_set, consistency_query, jaccard, modal_set, quality
from harness.metrics.summary import average, query_summary
from harness.parse import PARSER_VERSION
from harness.stats import cluster_samples, icc1, interval, paired_cluster_bootstrap
from harness.storage.db import Database


def aggregate(groups: Sequence[Sequence[Run]], corpus: Corpus) -> dict[str, float | None]:
    summaries = [query_summary(group, corpus.gold[group[0]["query_id"]]) for group in groups]
    result = {key: average([summary[key] for summary in summaries]) for key in summaries[0]}
    # Telemetry and status rates are run-level estimands, not averages of query means.
    pooled = query_summary(
        [run for group in groups for run in group], corpus.gold[groups[0][0]["query_id"]]
    )
    for key in (
        "G",
        "prompt_tokens",
        "reasoning_tokens",
        "seconds_per_run",
        "tokens_per_second",
        "availability",
        "format_compliance",
        "invalid_doc_rate",
        "parse_level_1",
        "parse_level_2",
    ):
        result[key] = pooled[key]
    icc_groups = {}
    for index, group in enumerate(groups):
        modal = modal_set(group)
        if modal is not None:
            icc_groups[str(index)] = [
                jaccard(cited_set(run), modal) if run["status"] != "format_fail" else 0.0
                for run in quality(group)
            ]
    result["icc1"] = icc1(icc_groups)
    for cls in ("U", "D", "C"):
        result[f"C_{cls}"] = average(
            [
                summary["C"]
                for group, summary in zip(groups, summaries, strict=True)
                if group[0]["query_class"] == cls
            ]
        )
    return result


def with_intervals(
    groups: dict[str, list[Run]], cfg: ExperimentConfig, corpus: Corpus
) -> dict[str, float | None]:
    point = aggregate(list(groups.values()), corpus)
    samples: dict[str, list[float]] = {key: [] for key in point}
    for draw in cluster_samples(groups, cfg.bootstrap_B, cfg.bootstrap_seed):
        values = aggregate(draw, corpus)
        for key, value in values.items():
            if value is not None:
                samples[key].append(value)
    result = point.copy()
    for key, values in samples.items():
        low, high = interval(values) if values else (None, None)
        result[f"{key}_low"], result[f"{key}_high"] = low, high
    return result


def write_csv(path: Path, rows: list[dict[str, Any]], columns: list[str] | None = None) -> None:
    frame = pd.DataFrame(rows) if rows else pd.DataFrame(columns=columns or [])
    frame.to_csv(path, index=False, encoding="utf-8", lineterminator="\n")


def paired_differences(
    groups: dict[tuple[str, str], dict[str, list[Run]]], cfg: ExperimentConfig, corpus: Corpus
) -> list[dict[str, Any]]:
    rows = []
    eligible = [model for model in cfg.models if not model.calibration]
    for a, b in combinations(eligible, 2):
        if (a.backend == "synthetic") != (b.backend == "synthetic"):
            continue
        for condition in cfg.conditions:
            left, right = groups.get((a.id, condition), {}), groups.get((b.id, condition), {})
            common = sorted(set(left) & set(right))
            if not common:
                continue
            left, right = {q: left[q] for q in common}, {q: right[q] for q in common}
            for metric in ("C", "A", "G"):

                def stat(runs: Sequence[Run], metric: str = metric) -> float:
                    if metric == "C":
                        return 100 * consistency_query(runs)
                    if metric == "A":
                        gold = corpus.gold[runs[0]["query_id"]]
                        return average([fact_correct(run, gold) for run in quality(runs)]) or 0.0
                    value = average([run["completion_tokens"] for run in quality(runs)])
                    if value is None:
                        raise ValueError("paired G requires recorded completion_tokens")
                    return value

                if any(not quality(group) for group in [*left.values(), *right.values()]):
                    continue
                low, high = paired_cluster_bootstrap(
                    left, right, stat, cfg.bootstrap_B, cfg.bootstrap_seed
                )
                difference = average([stat(left[q]) - stat(right[q]) for q in common])
                rows.append(
                    {
                        "model_a": a.id,
                        "model_b": b.id,
                        "condition": condition,
                        "metric": metric,
                        "difference": difference,
                        "low": low,
                        "high": high,
                        "detectable": low > 0 or high < 0,
                        "watermark": "SYNTHETIC DATA" if a.backend == "synthetic" else "",
                    }
                )
    return rows


def analyze(
    db: Database, cfg: ExperimentConfig, corpus: Corpus, parser_version: str = PARSER_VERSION
) -> dict[str, Any]:
    frame = analysis_frame(db, cfg, corpus, parser_version)
    data_hash = digest(canonical_json(frame))
    groups: dict[tuple[str, str], dict[str, list[Run]]] = {}
    for run in frame:
        groups.setdefault((run["model_id"], run["condition"]), {}).setdefault(
            run["query_id"], []
        ).append(run)
    summaries, per_query, statuses, floors = [], [], [], []
    for (model_id, condition), queries in sorted(groups.items()):
        model = next(model for model in cfg.models if model.id == model_id)
        label = {
            "model_id": model_id,
            "condition": condition,
            "arm": model.arm,
            "calibration": model.calibration,
            "synthetic": model.backend == "synthetic",
            "watermark": "SYNTHETIC DATA" if model.backend == "synthetic" else "",
            "spec_version": cfg.spec_version,
            "data_hash": data_hash,
        }
        incomplete = len(queries) != len(corpus.queries)
        for query_id, runs in sorted(queries.items()):
            infrastructure = sum(run["status"] == "infra_fail" for run in runs) / len(runs)
            expected = cfg.conditions[condition].runs_per_query
            cell_incomplete = infrastructure > 0.25 or len(runs) != expected
            incomplete |= cell_incomplete
            counts = Counter(run["status"] for run in runs)
            for status in ("ok", "format_fail", "invalid_doc_id", "infra_fail"):
                statuses.append(
                    {
                        **label,
                        "query_id": query_id,
                        "status": status,
                        "count": counts[status],
                        "attempted_runs": len(runs),
                    }
                )
            values = with_intervals({query_id: runs}, cfg, corpus)
            per_query.append(
                {
                    **label,
                    "query_id": query_id,
                    "query_class": runs[0]["query_class"],
                    "incomplete": cell_incomplete,
                    **values,
                }
            )
        values = with_intervals(queries, cfg, corpus)
        all_runs = [run for group in queries.values() for run in group]
        summary = {
            **label,
            "incomplete": incomplete,
            "embedding_status": "skipped",
            "pairwise_excluded_queries": sum(
                query_summary(group, corpus.gold[q])["pairwise_jaccard"] is None
                for q, group in queries.items()
            ),
            "missing_token_runs": sum(
                run["completion_tokens"] is None for run in quality(all_runs)
            ),
            "max_retry_round": max(run["retry_round"] for run in all_runs),
            "attempt_count": sum(run["attempts"] for run in all_runs),
            **values,
        }
        summaries.append(summary)
        if condition == "floor":
            floors.append(
                {
                    **label,
                    **{key: value for key, value in values.items() if key.startswith("floor_")},
                }
            )
    cfg.paths.exports.mkdir(parents=True, exist_ok=True)
    for filename, rows in [
        ("model_summary.csv", summaries),
        ("per_query.csv", per_query),
        ("status_counts.csv", statuses),
        ("noise_floor.csv", floors),
    ]:
        write_csv(cfg.paths.exports / filename, rows)
    write_csv(
        cfg.paths.exports / "paired_differences.csv",
        paired_differences(groups, cfg, corpus),
        ["model_a", "model_b", "condition", "metric", "difference", "low", "high", "watermark"],
    )
    meta = {
        "spec_version": cfg.spec_version,
        "config_hash": config_hash(cfg),
        "parser_version": parser_version,
        "bootstrap_B": cfg.bootstrap_B,
        "bootstrap_seed": cfg.bootstrap_seed,
        "data_hash": data_hash,
        "embedding_status": "skipped",
        "watermark": "SYNTHETIC DATA" if all(run["synthetic"] for run in frame) else "",
        "limitations": "Query-cluster intervals are coarse with 12 queries; quick has only 6.",
        "incomplete_model_conditions": [
            f"{s['model_id']}/{s['condition']}" for s in summaries if s["incomplete"]
        ],
    }
    (cfg.paths.exports / "meta.json").write_text(
        json.dumps(meta, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    return meta
