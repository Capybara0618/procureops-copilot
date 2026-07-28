from __future__ import annotations

import math
import random
from collections.abc import Callable, Sequence


def percentile(values: Sequence[float], quantile: float) -> float:
    if not values:
        return 0.0
    if not 0.0 <= quantile <= 1.0:
        raise ValueError("quantile must be between 0 and 1")
    ordered = sorted(float(value) for value in values)
    position = (len(ordered) - 1) * quantile
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return ordered[lower]
    return ordered[lower] + (ordered[upper] - ordered[lower]) * (position - lower)


def wilson_interval(successes: int, total: int, *, z: float = 1.959963984540054) -> tuple[float, float]:
    if total <= 0:
        return 0.0, 0.0
    rate = successes / total
    denominator = 1.0 + (z * z / total)
    centre = rate + (z * z / (2.0 * total))
    margin = z * math.sqrt((rate * (1.0 - rate) / total) + (z * z / (4.0 * total * total)))
    return max(0.0, (centre - margin) / denominator), min(1.0, (centre + margin) / denominator)


def bootstrap_interval(
    values: Sequence[float],
    *,
    statistic: Callable[[Sequence[float]], float] | None = None,
    samples: int = 2000,
    seed: int = 20260715,
) -> tuple[float, float]:
    if not values:
        return 0.0, 0.0
    if samples < 100:
        raise ValueError("samples must be at least 100")
    statistic = statistic or (lambda items: sum(items) / len(items))
    source = [float(value) for value in values]
    randomizer = random.Random(seed)
    estimates = [statistic([source[randomizer.randrange(len(source))] for _ in source]) for _ in range(samples)]
    return percentile(estimates, 0.025), percentile(estimates, 0.975)


def cluster_bootstrap_interval(
    clusters: Sequence[Sequence[float]],
    *,
    samples: int = 2000,
    seed: int = 20260715,
) -> tuple[float, float]:
    """Bootstrap whole scenario families so query variants are not treated as independent."""
    source = [[float(value) for value in cluster] for cluster in clusters if cluster]
    if not source:
        return 0.0, 0.0
    if samples < 100:
        raise ValueError("samples must be at least 100")
    randomizer = random.Random(seed)
    estimates: list[float] = []
    for _ in range(samples):
        sampled = [source[randomizer.randrange(len(source))] for _ in source]
        flattened = [value for cluster in sampled for value in cluster]
        estimates.append(sum(flattened) / len(flattened))
    return percentile(estimates, 0.025), percentile(estimates, 0.975)


def rounded_interval(interval: tuple[float, float], *, digits: int = 4) -> list[float]:
    return [round(interval[0], digits), round(interval[1], digits)]
