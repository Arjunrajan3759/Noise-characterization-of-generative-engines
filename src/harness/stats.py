"""Query-cluster, run-level two-stage resampling and unequal-size ICC(1)."""

import random
from collections.abc import Callable, Iterator, Mapping, Sequence
from statistics import mean
from typing import TypeVar

import numpy as np

T = TypeVar("T")


def cluster_samples(
    runs_by_query: Mapping[str, Sequence[T]], B: int, seed: int
) -> Iterator[list[list[T]]]:
    if B < 1 or not runs_by_query or any(not runs for runs in runs_by_query.values()):
        raise ValueError("bootstrap requires positive B and nonempty query groups")
    rng = random.Random(seed)
    keys = sorted(runs_by_query)
    for _ in range(B):
        sample = []
        for key in rng.choices(keys, k=len(keys)):
            runs = runs_by_query[key]
            sample.append(rng.choices(list(runs), k=len(runs)))
        yield sample


def interval(values: Sequence[float]) -> tuple[float, float]:
    if not values:
        raise ValueError("no bootstrap statistics defined")
    low, high = np.percentile(values, [2.5, 97.5])
    return float(low), float(high)


def cluster_bootstrap(
    runs_by_query: Mapping[str, Sequence[T]],
    per_query_stat: Callable[[Sequence[T]], float],
    B: int,
    seed: int,
) -> tuple[float, float]:
    return interval(
        [
            mean(per_query_stat(runs) for runs in sample)
            for sample in cluster_samples(runs_by_query, B, seed)
        ]
    )


def paired_cluster_bootstrap(
    runs_a: Mapping[str, Sequence[T]],
    runs_b: Mapping[str, Sequence[T]],
    per_query_stat: Callable[[Sequence[T]], float],
    B: int,
    seed: int,
) -> tuple[float, float]:
    if set(runs_a) != set(runs_b) or not runs_a or B < 1:
        raise ValueError("paired bootstrap requires identical nonempty query sets and positive B")
    if any(not runs_a[key] or not runs_b[key] for key in runs_a):
        raise ValueError("paired bootstrap requires nonempty groups")
    rng = random.Random(seed)
    keys = sorted(runs_a)
    values = []
    for _ in range(B):
        differences = []
        for key in rng.choices(keys, k=len(keys)):
            a, b = runs_a[key], runs_b[key]
            differences.append(
                per_query_stat(rng.choices(list(a), k=len(a)))
                - per_query_stat(rng.choices(list(b), k=len(b)))
            )
        values.append(mean(differences))
    return interval(values)


def icc1(values_by_group: Mapping[str, Sequence[float]]) -> float | None:
    groups = [list(values) for values in values_by_group.values() if values]
    count = len(groups)
    total = sum(len(group) for group in groups)
    if count < 2 or total <= count:
        return None
    grand_mean = mean(value for group in groups for value in group)
    msb = sum(len(group) * (mean(group) - grand_mean) ** 2 for group in groups) / (count - 1)
    msw = sum(sum((value - mean(group)) ** 2 for value in group) for group in groups) / (
        total - count
    )
    k0 = (total - sum(len(group) ** 2 for group in groups) / total) / (count - 1)
    denominator = msb + (k0 - 1) * msw
    return (msb - msw) / denominator if denominator else None
