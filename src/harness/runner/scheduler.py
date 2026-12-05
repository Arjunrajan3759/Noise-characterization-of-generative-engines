"""Seeded hosted interleaving and local single-model batches."""

import random
from itertools import zip_longest

from harness.runner.planner import Job


def order_jobs(jobs: list[Job], policy: dict[str, str], order_seed: int) -> list[Job]:
    rng = random.Random(order_seed)
    groups: dict[str, list[Job]] = {}
    for job in sorted(jobs, key=lambda job: job.run_key):
        groups.setdefault(job.model_id, []).append(job)
    model_ids = sorted(groups)
    rng.shuffle(model_ids)
    for group in groups.values():
        rng.shuffle(group)
    hosted = [groups[m] for m in model_ids if policy[m] == "hosted"]
    interleaved = [job for row in zip_longest(*hosted) for job in row if job is not None]
    local = [job for m in model_ids if policy[m] == "local" for job in groups[m]]
    return interleaved + local
