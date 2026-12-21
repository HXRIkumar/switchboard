import pytest

from switchboard_bench.stats import interval, paired_difference, pass_hat_k, task_pass_hat_k


def test_pass_hat_k_is_the_share_of_k_subsets_that_all_passed():
    # 3 of 4 passed: of the 6 pairs of attempts, 3 contain only passes.
    assert task_pass_hat_k([True, True, True, False], 2) == pytest.approx(0.5)
    assert task_pass_hat_k([True, True, True, False], 4) == 0


def test_pass_hat_1_is_the_mean_over_tasks():
    assert pass_hat_k({"a": [True, False], "b": [True, True]}, 1) == pytest.approx(0.75)


def test_more_attempts_than_were_made_is_an_error():
    with pytest.raises(ValueError, match="needs at least 3"):
        task_pass_hat_k([True, True], 3)


def test_interval_contains_the_estimate_and_collapses_without_variation():
    mixed = {str(i): [i % 3 > 0] * 2 for i in range(30)}
    low, high = interval(mixed, 1)
    assert low < pass_hat_k(mixed, 1) < high
    assert interval({"a": [True], "b": [True]}, 1) == (1, 1)


def test_paired_difference_needs_the_same_tasks():
    assert paired_difference({"a": [True]}, {"a": [False]}, 1) == (1, 1, 1)
    with pytest.raises(ValueError, match="same tasks"):
        paired_difference({"a": [True]}, {"b": [True]}, 1)
