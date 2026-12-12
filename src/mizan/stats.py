"""Small statistics helpers. Pure Python on purpose: no numpy dependency for a few hundred numbers."""

from __future__ import annotations

import random
from collections.abc import Sequence


def mean(values: Sequence[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def percentile(values: Sequence[float], q: float) -> float:
    """Linear-interpolated percentile, ``q`` in [0, 1]."""
    if not values:
        return 0.0
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    pos = q * (len(ordered) - 1)
    lo = int(pos)
    hi = min(lo + 1, len(ordered) - 1)
    frac = pos - lo
    return ordered[lo] * (1 - frac) + ordered[hi] * frac


def paired_bootstrap_ci(
    diffs: Sequence[float], samples: int = 1000, confidence: float = 0.95, seed: int = 7
) -> tuple[float, float, float]:
    """Mean of per-case differences with a bootstrap confidence interval.

    Cases are resampled with replacement. Because the same cases are scored on both the
    baseline and the pull request, working with per-case differences (a paired design)
    removes case-to-case difficulty from the noise and gives a much tighter interval than
    comparing two independent averages.

    Returns ``(mean, low, high)``.
    """
    n = len(diffs)
    if n == 0:
        return 0.0, 0.0, 0.0
    point = sum(diffs) / n
    if all(d == diffs[0] for d in diffs):
        return point, point, point
    rng = random.Random(seed)
    means: list[float] = []
    for _ in range(samples):
        total = 0.0
        for _ in range(n):
            total += diffs[rng.randrange(n)]
        means.append(total / n)
    means.sort()
    alpha = (1 - confidence) / 2
    return point, percentile(means, alpha), percentile(means, 1 - alpha)
