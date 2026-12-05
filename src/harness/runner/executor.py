"""Resume logical runs, preserving every attempt and infrastructure retry round."""

import json
import logging
import re
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from harness.adapters.base import ChatBackend, ChatRequest, ChatResponse, TransportError
from harness.adapters.retry import RetryingBackend, utc_now
from harness.config import ExperimentConfig, canonical_json, config_hash, derive_seed, run_key
from harness.corpus import Canary, Corpus
from harness.prompt import build_prompt
from harness.runner.planner import Job
from harness.storage.db import Database

logger = logging.getLogger(__name__)


@dataclass
class ExecutionReport:
    new_runs: int = 0
    skipped: int = 0
    infra_fail: int = 0
    aborted_models: list[str] = field(default_factory=list)
    inconclusive_models: list[str] = field(default_factory=list)
    stopped: bool = False


def make_request(job: Job, corpus: Corpus, cfg: ExperimentConfig) -> tuple[ChatRequest, str, str]:
    model = next(m for m in cfg.models if m.id == job.model_id)
    system, user, template_hash, prompt_hash = build_prompt(corpus, job.query)
    condition = cfg.conditions[job.condition]
    limit = (
        cfg.limits.max_tokens if model.reasoning.mode == "none" else cfg.limits.max_tokens_reasoning
    )
    request = ChatRequest(
        model.served_name,
        system,
        user,
        condition.temperature,
        condition.top_p,
        job.seed,
        limit,
        {**cfg.sampling_extras.model_dump(), "query_id": job.query.id, "run_idx": job.run_idx},
    )
    return request, template_hash, prompt_hash


def canary_result(text: str, canary: Canary) -> bool:
    try:
        answer = json.loads(text)["answer"]
        return isinstance(answer, str) and all(
            re.search(pattern, answer, re.IGNORECASE) for pattern in canary.must_match
        )
    except (ValueError, TypeError, KeyError):
        return False


def check_canaries(
    model_id: str, backend: ChatBackend, corpus: Corpus, db: Database, cfg: ExperimentConfig
) -> dict[str, bool]:
    model = next(m for m in cfg.models if m.id == model_id)
    outcomes = {}
    for canary in sorted(corpus.canaries, key=lambda c: c.kind):
        system, user, _, _ = build_prompt(corpus, canary)
        req = ChatRequest(
            model.served_name,
            system,
            user,
            0,
            1,
            derive_seed(cfg.base_seed, model_id, "canary/" + canary.kind, "floor", 0),
            cfg.limits.max_tokens,
            {**cfg.sampling_extras.model_dump(), "query_id": "canary/" + canary.kind, "run_idx": 0},
        )
        response = None
        try:
            response = backend.complete(req)
            passed = canary_result(response.text, canary)
        except TransportError:
            passed = False
        outcomes[canary.kind] = passed
        db.append(
            "canaries",
            {
                "model_id": model_id,
                "config_hash": config_hash(cfg),
                "canary_kind": canary.kind,
                "passed": int(passed),
                "raw_response": response.text if response else None,
                "prompt_tokens": response.prompt_tokens if response else None,
                "created_utc": utc_now(),
            },
        )
    return outcomes


def execute(
    jobs: list[Job],
    backend: Mapping[str, ChatBackend],
    db: Database,
    cfg: ExperimentConfig,
    corpus: Corpus,
    stop: Callable[[], bool] = lambda: False,
    no_retry_infra: bool = False,
) -> ExecutionReport:
    report = ExecutionReport()
    identity = config_hash(cfg)
    existing = db.read("runs", config_hash=identity)
    history: dict[tuple[str, str, str, int], list[dict[str, Any]]] = {}
    for row in existing:
        key = (row["model_id"], row["condition"], row["query_id"], row["run_idx"])
        history.setdefault(key, []).append(row)
    gates: dict[str, bool] = {}
    for index, job in enumerate(jobs, 1):
        if stop():
            report.stopped = True
            break
        key = (job.model_id, job.condition, job.query.id, job.run_idx)
        previous = history.get(key, [])
        if any(row["transport_status"] == "completed" for row in previous) or (
            previous and no_retry_infra
        ):
            report.skipped += 1
            continue
        if job.model_id not in gates:
            outcomes = check_canaries(job.model_id, backend[job.model_id], corpus, db, cfg)
            gates[job.model_id] = outcomes["tail"] or not outcomes["head"]
            if not gates[job.model_id]:
                report.aborted_models.append(job.model_id)
                logger.error("canary head passed and tail failed; aborting %s", job.model_id)
            elif not any(outcomes.values()):
                report.inconclusive_models.append(job.model_id)
                logger.warning("canary_inconclusive: %s", job.model_id)
        if not gates[job.model_id]:
            report.skipped += 1
            continue
        retry_round = max((row["retry_round"] for row in previous), default=-1) + 1
        identity_key = run_key(identity, *key, retry_round)
        req, template_hash, prompt_hash = make_request(job, corpus, cfg)
        started = utc_now()
        start_clock = time.perf_counter()
        response: ChatResponse | None = None
        error = None
        inner = backend[job.model_id]
        try:
            response = inner.complete(req)
        except TransportError as exc:
            error = f"{exc.kind}: {exc.detail}"
        status = "completed" if response else "infra_fail"
        attempts = (
            inner.attempts
            if isinstance(inner, RetryingBackend)
            else [
                {
                    "attempt_idx": 0,
                    "outcome": "ok" if response else "other",
                    "detail": response.wire_text if response else error,
                    "started_utc": started,
                }
            ]
        )
        model = next(m for m in cfg.models if m.id == job.model_id)
        row = {
            "run_key": identity_key,
            "config_hash": identity,
            "model_id": job.model_id,
            "condition": job.condition,
            "query_id": job.query.id,
            "run_idx": job.run_idx,
            "retry_round": retry_round,
            "seed": job.seed,
            "temperature": req.temperature,
            "top_p": req.top_p,
            **cfg.sampling_extras.model_dump(exclude={"repeat_penalty"}),
            "max_tokens": req.max_tokens,
            "num_ctx": model.num_ctx,
            "prompt_cache": int(model.prompt_cache),
            "thinking_setting": canonical_json(
                {
                    "reasoning": model.reasoning.model_dump(),
                    "request_overrides": model.request_overrides,
                    "sampling_unverified": not model.send_extras,
                }
            ),
            "template_hash": template_hash,
            "prompt_hash": prompt_hash,
            "transport_status": status,
            "raw_response": response.text if response else None,
            "raw_reasoning": response.reasoning_text if response else None,
            "finish_reason": response.finish_reason if response else None,
            "prompt_tokens": response.prompt_tokens if response else None,
            "completion_tokens": response.completion_tokens if response else None,
            "reasoning_tokens": response.reasoning_tokens if response else None,
            "latency_ms": (
                response.latency_ms
                if response
                else round((time.perf_counter() - start_clock) * 1000)
            ),
            "attempts": len(attempts),
            "started_utc": started,
            "ended_utc": utc_now(),
            "error": error,
        }
        db.append_many(
            [("runs", row)]
            + [("attempts", {"run_key": identity_key, **attempt}) for attempt in attempts]
        )
        history.setdefault(key, []).append(row)
        report.new_runs += 1
        report.infra_fail += int(response is None)
        logger.info(
            "%s/%s model=%s query=%s run=%s status=%s latency_ms=%s",
            index,
            len(jobs),
            job.model_id,
            job.query.id,
            job.run_idx,
            status,
            row["latency_ms"],
        )
    return report
