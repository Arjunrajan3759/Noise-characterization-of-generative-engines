"""Stable logical jobs independent of execution order."""

from dataclasses import dataclass

from harness.config import ExperimentConfig, config_hash, derive_seed, run_key
from harness.corpus import Corpus, Query


@dataclass(frozen=True)
class Job:
    model_id: str
    condition: str
    query: Query
    run_idx: int
    seed: int
    run_key: str


def plan_jobs(cfg: ExperimentConfig, corpus: Corpus, queries: list[Query]) -> list[Job]:
    identity = config_hash(cfg)
    jobs = sorted(
        [
            Job(
                model.id,
                condition,
                query,
                index,
                derive_seed(cfg.base_seed, model.id, query.id, condition, index),
                run_key(identity, model.id, condition, query.id, index),
            )
            for model in cfg.models
            for condition, settings in cfg.conditions.items()
            for query in queries
            for index in range(settings.runs_per_query)
        ],
        key=lambda job: job.run_key,
    )
    if len({job.seed for job in jobs}) != len(jobs):
        raise ValueError("derived seed collision in experiment; refusing to reuse seeds")
    return jobs
