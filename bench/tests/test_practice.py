import pytest

from switchboard_bench.practice import MAX_EACH, PARTIAL, advantages, by_task, next_tasks, summary, worth


def sim(task="1", trial=0, reward=0.0, changes=(), ended="user_stop"):
    checks = [{"action_match": match, "tool_type": "write"} for match in changes] + [{"action_match": True, "tool_type": "read"}]
    info = {"reward": reward, "action_checks": checks}
    return {"run": "rl-0", "domain": "retail", "task_id": task, "trial": trial, "termination_reason": ended, "reward_info": info}


def test_a_solved_problem_is_worth_more_than_any_unsolved_one():
    assert worth(sim(reward=1.0)) == 1.0
    assert worth(sim(changes=(True, True))) == PARTIAL  # every expected change was made, and something else went wrong
    assert worth(sim(changes=(True, False))) == PARTIAL / 2
    assert worth(sim()) == 0.0  # looking things up earns nothing


def test_attempts_are_judged_against_the_same_task_and_sum_to_zero():
    sims = [sim(trial=t, reward=float(t > 0)) for t in range(6)] + [sim("2", trial=t) for t in range(6)]
    chosen = advantages(sims)
    assert {s["task_id"] for s, _ in chosen} == {"1"}  # nothing to compare where every attempt went the same way
    above, below = [a for _, a in chosen if a > 0], [a for _, a in chosen if a < 0]
    assert len(above) == MAX_EACH
    assert below == [pytest.approx(-5 / 6)]
    assert sum(above) + sum(below) == pytest.approx(0)


def test_partial_progress_can_be_told_apart_on_a_task_that_is_never_solved():
    chosen = advantages([sim(trial=0, changes=(True, False)), sim(trial=1, changes=(False, False))])
    assert sorted(round(a, 3) for _, a in chosen) == [-0.1, 0.1]


def test_technical_failures_say_nothing_about_the_model():
    sims = [sim(trial=0, reward=1.0), sim(trial=1, ended="timeout"), sim(trial=2, ended="infrastructure_error")]
    assert advantages(sims) == []
    assert summary(sims)["left_out"] == 2


def test_the_next_round_repeats_what_is_not_reliable_yet():
    solved = [sim(str(task), trial, 1.0) for task in range(100, 300) for trial in range(2)]
    shaky = [sim("1", trial, float(trial)) for trial in range(2)]
    tasks = next_tasks(solved + shaky, "rl-0")["retail"]
    assert "1" in tasks
    assert 30 < len(tasks) < 75  # about a quarter of the 200 that are always solved
    assert len(by_task(solved)) == 200
