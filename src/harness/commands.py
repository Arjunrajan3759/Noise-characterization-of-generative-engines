"""CLI operations shared by the demo and explicit commands."""

import logging
import signal
from dataclasses import asdict
from typing import Any

from harness.adapters.base import ChatBackend
from harness.adapters.fake import SyntheticBackend
from harness.adapters.openai_compat import OpenAICompatBackend
from harness.adapters.ratelimit import RateLimitedBackend
from harness.adapters.retry import RetryingBackend, utc_now
from harness.config import ExperimentConfig, canonical_json, check_spec_version, config_hash
from harness.corpus import Corpus, load_corpus
from harness.provenance import collect_provenance, runtime_metadata
from harness.runner.executor import execute
from harness.runner.planner import plan_jobs
from harness.runner.scheduler import order_jobs
from harness.storage.db import Database


def backends(cfg: ExperimentConfig) -> dict[str, ChatBackend]:
    result = {}
    for model in cfg.models:
        policy = getattr(cfg.execution, model.arm)
        inner = (
            SyntheticBackend(model.synthetic)
            if model.backend == "synthetic"
            else OpenAICompatBackend(model, policy.timeout_s)
        )
        limited = RateLimitedBackend(
            inner, policy.rpm_cap if model.backend != "synthetic" else None
        )
        result[model.id] = RetryingBackend(
            limited,
            policy,
            observe=lambda a: logging.getLogger(__name__).info(
                "attempt=%s outcome=%s", a["attempt_idx"], a["outcome"]
            ),
        )
    return result


def initialize(db: Database, cfg: ExperimentConfig, allow_dirty: bool) -> None:
    provenance = collect_provenance(allow_dirty)
    identity = config_hash(cfg)
    if not db.read("experiments", config_hash=identity):
        db.append(
            "experiments",
            {
                "config_hash": identity,
                "spec_version": cfg.spec_version,
                "git_commit": provenance["git_commit"],
                "hardware_json": canonical_json(provenance),
                "config_json": canonical_json(cfg.model_dump(mode="json")),
                "created_utc": utc_now(),
            },
        )
    for model in cfg.models:
        if not db.read("models", model_id=model.id):
            db.append(
                "models",
                {
                    "model_id": model.id,
                    "arm": model.arm,
                    "provider_model": model.served_name,
                    "file_sha256": model.file_sha256,
                    "quant": model.quant,
                    "runtime": model.runtime,
                    "runtime_version": model.runtime_version,
                    "endpoint": model.endpoint,
                    "verified_json": canonical_json(
                        runtime_metadata(model, getattr(cfg.execution, model.arm).timeout_s)
                    ),
                },
            )


def run(
    cfg: ExperimentConfig,
    allow_dirty: bool = False,
    model: str | None = None,
    condition: str | None = None,
    no_retry_infra: bool = False,
) -> dict[str, Any]:
    check_spec_version(cfg)
    collect_provenance(allow_dirty)
    for entry in cfg.models:
        if entry.backend != "synthetic" and entry.arm == "local" and not entry.file_sha256:
            raise ValueError(f"{entry.id}: null file_sha256; complete admission before running")
    corpus = load_corpus(cfg.paths)
    jobs = plan_jobs(cfg, corpus, corpus.queries)
    if model is not None and model not in {m.id for m in cfg.models}:
        raise ValueError("unknown model")
    if condition is not None and condition not in cfg.conditions:
        raise ValueError("unknown condition")
    jobs = [
        j
        for j in jobs
        if (model is None or j.model_id == model)
        and (condition is None or j.condition == condition)
    ]
    jobs = order_jobs(jobs, {m.id: m.arm for m in cfg.models}, cfg.order_seed)
    stopping = False

    def stop(signum: int, frame: Any) -> None:
        nonlocal stopping
        stopping = True

    previous = signal.signal(signal.SIGINT, stop)
    try:
        with Database(cfg.paths.db) as db:
            initialize(db, cfg, allow_dirty)
            result = execute(jobs, backends(cfg), db, cfg, corpus, lambda: stopping, no_retry_infra)
        return asdict(result)
    finally:
        signal.signal(signal.SIGINT, previous)


def doctor(cfg: ExperimentConfig, strict: bool = False) -> list[str]:
    errors = []
    try:
        check_spec_version(cfg)
    except ValueError as exc:
        errors.append(str(exc))
    try:
        load_corpus(cfg.paths, strict)
    except (ValueError, OSError) as exc:
        errors.append(str(exc))
    for model in cfg.models:
        if model.backend == "synthetic":
            continue
        if model.arm == "local" and model.file_sha256 is None:
            errors.append(f"{model.id}: null file_sha256")
        metadata = runtime_metadata(model, min(2, getattr(cfg.execution, model.arm).timeout_s))
        if metadata.get("metadata_unavailable"):
            errors.append(f"{model.id}: unreachable metadata endpoint {model.endpoint}/models")
    return errors


def plan(cfg: ExperimentConfig, corpus: Corpus) -> str:
    jobs = plan_jobs(cfg, corpus, corpus.queries)
    return canonical_json(
        {
            "config_hash": config_hash(cfg),
            "job_count": len(jobs),
            "jobs": [
                {
                    "run_key": j.run_key,
                    "model": j.model_id,
                    "query": j.query.id,
                    "condition": j.condition,
                    "run_idx": j.run_idx,
                    "seed": j.seed,
                }
                for j in jobs
            ],
        }
    )
