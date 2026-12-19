from __future__ import annotations

import pytest

from switchboard.evals.judge_check import agreement
from switchboard.evals.metrics import bootstrap_ci, hit_at, paired_difference, pass_hat_k, precision_recall, reciprocal_rank, wilson


def test_retrieval_metrics():
    assert hit_at(["a", "b", "c"], ["c"], 3)
    assert not hit_at(["a", "b", "c"], ["c"], 2)
    assert reciprocal_rank(["a", "b", "c"], ["c", "b"]) == 0.5
    assert reciprocal_rank(["a"], ["z"]) == 0.0


def test_pass_hat_k_punishes_inconsistency():
    assert pass_hat_k([[True] * 3, [False] * 3], 3) == 0.5
    assert pass_hat_k([[True, True, False]], 1) == pytest.approx(2 / 3)
    assert pass_hat_k([[True, True, False]], 2) == pytest.approx(1 / 3)  # one of the three pairs
    assert pass_hat_k([[True, True, False]], 3) == 0.0


def test_bootstrap_resamples_cases_not_attempts():
    cases = [[1.0], [0.0]] * 20
    mean, low, high = bootstrap_ci(cases)
    assert mean == 0.5
    assert low < 0.5 < high
    # Repeating every attempt three times adds no information, so the interval must not shrink.
    assert bootstrap_ci([c * 3 for c in cases]) == (mean, low, high)


def test_pairing_detects_a_small_consistent_gain():
    a = [n % 2 for n in range(40)]
    b = [min(1, x + (n % 10 == 0)) for n, x in enumerate(a)]
    diff, low, _ = paired_difference(a, b)
    assert diff == pytest.approx(0.1)
    assert low > 0


def test_wilson_matches_published_values():
    assert wilson(8, 10) == pytest.approx((0.4902, 0.9433), abs=1e-3)
    assert wilson(10, 10)[0] == pytest.approx(0.7225, abs=1e-3)
    assert wilson(0, 0) == (0.0, 1.0)


def test_precision_and_recall_are_undefined_without_cases():
    assert precision_recall([True, True, False, False], [True, False, True, False]) == (0.5, 0.5)
    assert precision_recall([False], [False]) == (None, None)


def test_agreement_is_corrected_for_chance():
    assert agreement([True, True, False, False], [True, True, False, False])["kappa"] == 1.0
    assert agreement([True, False, True, False], [True, True, False, False])["kappa"] == 0.0
    # Always answering yes agrees 90% of the time here and shows no judgement at all.
    result = agreement([True] * 10, [True] * 9 + [False])
    assert (result["agreement"], result["kappa"]) == (0.9, pytest.approx(0.0))
