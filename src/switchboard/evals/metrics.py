"""The arithmetic behind the published numbers. Pure functions, each small enough to check by hand."""

from __future__ import annotations

import math
from collections.abc import Sequence

import numpy as np


def percentile(values: Sequence[float], p: float) -> float:
    return float(np.percentile(values, p))


def hit_at(ranked: Sequence[str], gold: Sequence[str], k: int) -> bool:
    """Is a passage that answers the question among the first k? Each gold passage answers it on its own."""
    return any(item in gold for item in ranked[:k])


def reciprocal_rank(ranked: Sequence[str], gold: Sequence[str]) -> float:
    return next((1 / n for n, item in enumerate(ranked, 1) if item in gold), 0.0)


def pass_hat_k(passes_per_case: Sequence[Sequence[bool]], k: int) -> float:
    """The chance that k independent attempts at the same case all succeed, averaged over cases.

    C(passes, k) / C(trials, k) is the unbiased estimate for one case. An average success rate hides
    unreliability: a system that solves every case half of the time scores 50%, and 12.5% here at k=3.
    """
    return float(np.mean([math.comb(sum(p), k) / math.comb(len(p), k) for p in passes_per_case]))


def bootstrap_ci(values_per_case: Sequence[Sequence[float]], n_boot: int = 4000, seed: int = 0) -> tuple[float, float, float]:
    """Mean and 95% interval, resampling whole cases.

    Attempts at the same case are alike, so counting them as independent would make the interval too narrow.
    """
    means = np.array([np.mean(v) for v in values_per_case], dtype=float)
    picks = np.random.default_rng(seed).integers(0, len(means), size=(n_boot, len(means)))
    low, high = np.percentile(means[picks].mean(axis=1), [2.5, 97.5])
    return float(means.mean()), float(low), float(high)


def paired_difference(a: Sequence[float], b: Sequence[float], n_boot: int = 4000, seed: int = 0) -> tuple[float, float, float]:
    """Mean of b - a over the same cases, with a 95% interval. Pairing removes how hard each case is from the comparison."""
    return bootstrap_ci([[y - x] for x, y in zip(a, b, strict=True)], n_boot, seed)


def wilson(successes: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """95% interval for a proportion. Unlike the usual formula it stays sensible at 0% and 100%."""
    if n == 0:
        return 0.0, 1.0
    p = successes / n
    centre, spread = p + z * z / (2 * n), z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return max(0.0, (centre - spread) / (1 + z * z / n)), min(1.0, (centre + spread) / (1 + z * z / n))


def precision_recall(expected: Sequence[bool], actual: Sequence[bool]) -> tuple[float | None, float | None]:
    """None when there is nothing to measure, which is different from zero."""
    hits = sum(e and a for e, a in zip(expected, actual, strict=True))
    return (hits / sum(actual) if any(actual) else None), (hits / sum(expected) if any(expected) else None)
