"""pass^k and its uncertainty.

pass^k is the chance that k independent attempts at the same task all succeed. With s successes in
n attempts, C(s, k) / C(n, k) estimates it without bias. Attempts at one task are not independent
of each other across the benchmark, so intervals resample tasks, never single attempts.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from math import comb

import numpy as np

Attempts = Mapping[str, Sequence[bool]]  # task id -> whether each attempt passed


def task_pass_hat_k(attempts: Sequence[bool], k: int) -> float:
    n, s = len(attempts), sum(attempts)
    if not 1 <= k <= n:
        raise ValueError(f"pass^{k} needs at least {k} attempts, got {n}")
    return comb(s, k) / comb(n, k)


def pass_hat_k(results: Attempts, k: int) -> float:
    return float(np.mean([task_pass_hat_k(a, k) for a in results.values()]))


def _bootstrap(per_task: np.ndarray, resamples: int, seed: int) -> tuple[float, float]:
    rng = np.random.default_rng(seed)
    picks = rng.integers(0, len(per_task), size=(resamples, len(per_task)))
    low, high = np.percentile(per_task[picks].mean(axis=1), [2.5, 97.5])
    return float(low), float(high)


def interval(results: Attempts, k: int, *, resamples: int = 10_000, seed: int = 0) -> tuple[float, float]:
    """95% bootstrap interval for pass^k, over tasks."""
    return _bootstrap(np.array([task_pass_hat_k(a, k) for a in results.values()]), resamples, seed)


def paired_difference(ours: Attempts, baseline: Attempts, k: int, *, resamples: int = 10_000, seed: int = 0) -> tuple[float, float, float]:
    """Difference in pass^k on the same tasks, with its 95% interval."""
    if ours.keys() != baseline.keys():
        raise ValueError("a paired comparison needs the same tasks on both sides")
    diff = np.array([task_pass_hat_k(ours[t], k) - task_pass_hat_k(baseline[t], k) for t in ours])
    return (float(diff.mean()), *_bootstrap(diff, resamples, seed))
