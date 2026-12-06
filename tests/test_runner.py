import json
from dataclasses import replace
from pathlib import Path

import pytest

from harness import commands
from harness.adapters.base import ChatResponse, TransportError
from harness.adapters.fake import ScriptedBackend
from harness.adapters.retry import RetryingBackend
from harness.config import ExperimentConfig, load_config
from harness.corpus import Canary, load_corpus
from harness.runner.executor import canary_result, execute
from harness.runner.planner import plan_jobs
from harness.runner.scheduler import order_jobs
from harness.storage.db import Database


@pytest.mark.parametrize(
    "text,expected",
    [
        ('{"answer": amber-kite, "cited_doc_ids": [D99]}', True),
        ("The passphrase is AMBER-KITE.", True),
        ('{"answer": "wrong", "cited_doc_ids": ["D01"]}', False),
        ("The passphrase is blue-sparrow.", False),
    ],
)
def test_canary_matches_raw_text(text: str, expected: bool) -> None:
    canary = Canary(
        kind="head",
        doc_id="D01",
        text="What is the passphrase?",
        must_match=[r"\bpassphrase\b|\banswer\b", r"\bamber-kite\b"],
    )
    assert canary_result(text, canary) is expected


def test_invalid_json_canaries_allow_execution(cfg: ExperimentConfig) -> None:
    corpus = load_corpus(cfg.paths)
    job = next(
        j for j in plan_jobs(cfg, corpus, corpus.queries) if j.query.id == "Q01" and j.run_idx == 0
    )
    backend = scripted(True, True, [reply("amber-kite")])
    raw_head = "The head passphrase is amber-kite. This is not JSON."
    raw_tail = '{"answer": violet-comet, "cited_doc_ids": [D99]}'
    backend.script[("canary/head", 0)] = [replace(reply(""), text=raw_head)]
    backend.script[("canary/tail", 0)] = [replace(reply(""), text=raw_tail)]
    with Database(cfg.paths.db) as db:
        commands.initialize(db, cfg, True)
        report = execute([job], {job.model_id: backend}, db, cfg, corpus)
        assert report.new_runs == 1 and not report.aborted_models
        rows = db.read("canaries")
        assert [row["passed"] for row in rows] == [1, 1]
        assert [row["raw_response"] for row in rows] == [raw_head, raw_tail]


def reply(answer: str) -> ChatResponse:
    return ChatResponse(
        json.dumps({"answer": answer, "cited_doc_ids": ["D01"]}),
        None,
        "stop",
        10,
        3,
        0,
        1,
        {"synthetic": True},
    )


def scripted(
    head: bool, tail: bool, outputs: list[ChatResponse | TransportError]
) -> ScriptedBackend:
    return ScriptedBackend(
        {
            ("canary/head", 0): [reply("amber-kite" if head else "wrong")],
            ("canary/tail", 0): [reply("violet-comet" if tail else "wrong")],
            ("Q01", 0): outputs,
        }
    )


@pytest.mark.parametrize(
    "head,tail,aborted,inconclusive",
    [
        (True, True, False, False),
        (True, False, True, False),
        (False, False, False, True),
    ],
)
def test_canary_gate(
    cfg: ExperimentConfig, head: bool, tail: bool, aborted: bool, inconclusive: bool
) -> None:
    corpus = load_corpus(cfg.paths)
    job = next(
        j for j in plan_jobs(cfg, corpus, corpus.queries) if j.query.id == "Q01" and j.run_idx == 0
    )
    inner = scripted(head, tail, [reply("amber-kite")])
    with Database(cfg.paths.db) as db:
        commands.initialize(db, cfg, True)
        result = execute([job], {job.model_id: inner}, db, cfg, corpus)
        assert bool(result.aborted_models) == aborted
        assert bool(result.inconclusive_models) == inconclusive
        assert result.new_runs == int(not aborted)
        assert len(db.read("canaries")) == 2


def test_infrastructure_rounds(cfg: ExperimentConfig) -> None:
    corpus = load_corpus(cfg.paths)
    job = next(
        j for j in plan_jobs(cfg, corpus, corpus.queries) if j.query.id == "Q01" and j.run_idx == 0
    )
    with Database(cfg.paths.db) as db:
        commands.initialize(db, cfg, True)
        inner = scripted(True, True, [TransportError("timeout", "failed")] * 3)
        wrapped = RetryingBackend(inner, cfg.execution.local, lambda _: None)
        assert execute([job], {job.model_id: wrapped}, db, cfg, corpus).infra_fail == 1
        assert len(db.read("attempts")) == 5 - 2  # canaries use their own gate table
        assert (
            execute([job], {job.model_id: inner}, db, cfg, corpus, no_retry_infra=True).new_runs
            == 0
        )
        inner = scripted(True, True, [reply("amber-kite")])
        assert execute([job], {job.model_id: inner}, db, cfg, corpus).new_runs == 1
        rows = db.read("runs")
        assert [r["retry_round"] for r in rows] == [0, 1]
        assert rows[0]["seed"] == rows[1]["seed"]
        assert execute([job], {job.model_id: inner}, db, cfg, corpus).new_runs == 0


def test_crash_and_resume(cfg: ExperimentConfig) -> None:
    corpus = load_corpus(cfg.paths)
    jobs = plan_jobs(cfg, corpus, corpus.queries)
    backend = commands.backends(cfg)
    with Database(cfg.paths.db) as db:
        commands.initialize(db, cfg, True)
        counter = 0

        def crash() -> bool:
            nonlocal counter
            counter += 1
            if counter == 4:
                raise RuntimeError("simulated crash")
            return False

        with pytest.raises(RuntimeError, match="simulated crash"):
            execute(jobs, backend, db, cfg, corpus, crash)
        assert len(db.read("runs")) == 3
        execute(jobs, backend, db, cfg, corpus)
        recovered = {r["run_key"]: r["raw_response"] for r in db.read("runs")}
        assert set(recovered) == {j.run_key for j in jobs}
        assert execute(jobs, backend, db, cfg, corpus).new_runs == 0
        with Database(cfg.paths.db.with_name("uninterrupted.sqlite")) as clean:
            commands.initialize(clean, cfg, True)
            execute(jobs, commands.backends(cfg), clean, cfg, corpus)
            assert recovered == {r["run_key"]: r["raw_response"] for r in clean.read("runs")}


def test_plan_order_and_stop(cfg: ExperimentConfig) -> None:
    corpus = load_corpus(cfg.paths)
    assert commands.plan(cfg, corpus) == commands.plan(cfg, corpus)
    jobs = plan_jobs(cfg, corpus, corpus.queries)
    hosted = [replace(j, model_id="hosted/test", run_key="h" + j.run_key) for j in jobs]
    mixed = jobs + hosted
    policy = {cfg.models[0].id: "local", "hosted/test": "hosted"}
    assert order_jobs(mixed, policy, 1) == order_jobs(mixed, policy, 1)
    assert {j.run_key for j in order_jobs(mixed, policy, 1)} == {j.run_key for j in mixed}
    with Database(cfg.paths.db) as db:
        commands.initialize(db, cfg, True)
        result = execute(jobs, commands.backends(cfg), db, cfg, corpus, lambda: True)
        assert result.stopped and not db.read("runs")


def test_load_quick_and_dirty_guard(monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = load_config(Path("configs/quick.yaml"))
    assert cfg.demo and len(cfg.models) == 3
    monkeypatch.setattr("harness.provenance.git_state", lambda root: ("a" * 40, True))
    with pytest.raises(ValueError, match="dirty"):
        commands.run(cfg)
