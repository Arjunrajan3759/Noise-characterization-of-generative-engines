import json
from collections.abc import Sequence
from statistics import mean
from typing import Any

import pytest

from harness.config import ExperimentConfig
from harness.corpus import Gold, load_corpus
from harness.metrics.answers import accuracy, answer_similarity
from harness.metrics.sources import (
    consistency,
    consistency_query,
    jaccard,
    modal_set,
    pairwise_jaccard,
    rbo,
    source_scores,
)
from harness.metrics.summary import generated_tokens, noise_floor, query_summary
from harness.parse import canonical_doc_id, parse_database, parse_output
from harness.stats import cluster_bootstrap, icc1, paired_cluster_bootstrap
from harness.storage.db import Database


def row(status: str = "ok", ids: list[str] | None = None, answer: str = "18") -> dict[str, Any]:
    return dict(
        status=status,
        cited_doc_ids=ids if ids is not None else ["D01"],
        answer=answer,
        completion_tokens=10,
        reasoning_tokens=3,
        prompt_tokens=100,
        latency_ms=2000,
        parse_level=1,
    )


@pytest.mark.parametrize(
    "text,status,level",
    [
        ('{"answer":"x","cited_doc_ids":[" d01 "]}', "ok", 1),
        ('```json\n{"answer":"x","cited_doc_ids":[]}\n```', "ok", 2),
        ('hello {"answer":"x","cited_doc_ids":["D99"]} end', "invalid_doc_id", 2),
        ('{"answer":"a } { \\" b","cited_doc_ids":[]}', "ok", 1),
        ('{"answer":1,"cited_doc_ids":[]}', "format_fail", None),
        ('{"answer":"x","cited_doc_ids":[1]}', "format_fail", None),
        ('{"answer":"x","cited_doc_ids":{}}', "format_fail", None),
        ('{"answer":"x","cited_doc_ids":[]', "format_fail", None),
        ('bad {invalid} {"answer":"x","cited_doc_ids":[]}', "format_fail", None),
        ("[]", "format_fail", None),
        ("null", "format_fail", None),
    ],
)
def test_parser(text: str, status: str, level: int | None) -> None:
    result = parse_output(text, {"D01"})
    assert (result.status, result.parse_level) == (status, level)
    assert canonical_doc_id(" d01 ") == "D01"
    assert canonical_doc_id("https://example.test/D01") == "HTTPS://EXAMPLE.TEST/D01"


def test_m1_to_m5() -> None:
    values = [row(ids=["D02"]), row(), row("format_fail"), row("infra_fail")]
    assert modal_set(values) == ("D01",)
    assert consistency_query(values) == pytest.approx(1 / 3)
    assert consistency({"Q01": values}) == {"Q01": pytest.approx(1 / 3)}
    assert consistency_query([row("format_fail")]) == 0
    assert consistency_query([row(ids=[])]) == 1
    gold = Gold(id="Q01", gold_doc_ids=["D01"], must_match=["18"], must_not_match=["40"])
    assert accuracy({"Q01": values}, {"Q01": gold})["Q01"] == pytest.approx(2 / 3)
    assert source_scores(["D01", "D02"], ["D01", "D03"]) == (0.5, 0.5, 0.5)
    assert source_scores([], ["D01"]) == (0, 0, 0)
    assert source_scores(["D01"], []) == (0, 0, 0)
    assert generated_tokens(values) == 10  # reasoning is already included
    assert jaccard([], []) == 1
    assert pairwise_jaccard([["D01"], ["D01", "D02"]]) == 0.5
    assert pairwise_jaccard([["D01"]]) is None
    assert rbo([], []) == 1 and rbo([], ["D01"]) == 0
    assert rbo(["D01", "D02"], ["D01", "D03"]) == pytest.approx(0.145)


class FakeEmbedder:
    def embed(self, texts: Sequence[str]) -> Sequence[Sequence[float]]:
        return [[1, 0] if text == "18" else [0, 1] for text in texts]


def test_m6_to_m13() -> None:
    values = [row(), row("invalid_doc_id", ["D99"], "wrong"), row("format_fail"), row("infra_fail")]
    gold = Gold(id="Q01", gold_doc_ids=["D01"], must_match=["18"], must_not_match=["40"])
    stats = query_summary(values, gold, FakeEmbedder())
    assert answer_similarity(values, FakeEmbedder()) == 0
    assert answer_similarity(values) is None
    assert stats["format_compliance"] == pytest.approx(2 / 3)
    assert stats["parse_level_1"] == 1
    assert stats["invalid_doc_rate"] == pytest.approx(1 / 3)
    assert stats["availability"] == 0.75
    assert stats["seconds_per_run"] == 2 and stats["tokens_per_second"] == 5
    assert stats["floor_answer"] == 0.5 and stats["floor_cited"] == 0.5
    assert noise_floor([row(answer="18 "), row(answer="18")]) == (0, 0)
    assert noise_floor([row("format_fail")]) == (None, None)
    assert icc1({"a": [1, 1], "b": [2, 2]}) == 1
    assert icc1({"a": [1, 1], "b": [1, 1]}) is None
    assert icc1({"a": [1, 2]}) is None
    # MSB=10.8, MSW=10/3, k0=2.4, so ICC=14/29.
    assert icc1({"a": [0, 2], "b": [2, 4, 6]}) == pytest.approx(14 / 29)
    assert consistency({"U": [row()], "D": [row("format_fail")], "C": [row()]}) == {
        "U": 1,
        "D": 0,
        "C": 1,
    }


def test_bootstrap() -> None:
    groups = {"a": [1.0] * 4, "b": [1.0] * 4}
    assert cluster_bootstrap(groups, mean, 100, 7) == (1, 1)
    assert paired_cluster_bootstrap(groups, groups, mean, 100, 7) == (0, 0)
    diverse = {"a": [0.0, 2.0, 4.0], "b": [2.0, 4.0, 6.0], "c": [1.0, 3.0, 5.0]}
    ci = cluster_bootstrap(diverse, mean, 500, 7)
    assert ci[0] < 3 < ci[1]
    assert ci == cluster_bootstrap(dict(reversed(list(diverse.items()))), mean, 500, 7)
    low, high = paired_cluster_bootstrap(diverse, diverse, mean, 500, 7)
    assert low < 0 < high


def test_bootstrap_coverage() -> None:
    import random

    rng = random.Random(19)
    covered = 0
    for index in range(30):
        groups = {str(q): [rng.gauss(0, 1) for _ in range(12)] for q in range(20)}
        low, high = cluster_bootstrap(groups, mean, 200, index)
        covered += low <= 0 <= high
    assert covered >= 25


def test_offline_parse_append(cfg: ExperimentConfig) -> None:
    from harness import commands
    from harness.runner.executor import execute
    from harness.runner.planner import plan_jobs

    corpus = load_corpus(cfg.paths)
    with Database(cfg.paths.db) as db:
        commands.initialize(db, cfg, True)
        execute(plan_jobs(cfg, corpus, corpus.queries)[:2], commands.backends(cfg), db, cfg, corpus)
        raw = db.read("runs")
        assert parse_database(db, {d.id for d in corpus.documents}) == 2
        assert parse_database(db, {d.id for d in corpus.documents}) == 0
        assert raw == db.read("runs")
        assert all(json.loads(p["cited_json"]) for p in db.read("parsed"))
