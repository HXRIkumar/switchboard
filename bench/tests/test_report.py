import json

from switchboard_bench.report import attempts
from switchboard_bench.splits import DEV_TASKS, task_ids


def sim(task, reward, reason="user_stop"):
    return {"domain": "retail", "task_id": task, "reward_info": None if reward is None else {"reward": reward}, "termination_reason": reason}


def test_a_crashed_attempt_is_not_a_failed_attempt():
    assert attempts([sim("1", 1.0), sim("1", None, "infrastructure_error"), sim("1", 0.0)]) == {"retail/1": [True, False]}


def test_running_out_of_steps_is_a_failed_attempt():
    assert attempts([sim("1", None, "max_steps")]) == {"retail/1": [False]}


def test_splits_are_disjoint_stable_and_cover_the_benchmark(tmp_path):
    folder = tmp_path / "tau2" / "domains" / "retail"
    folder.mkdir(parents=True)
    official = {"train": [str(i) for i in range(74)], "test": [str(i) for i in range(100, 140)]}
    (folder / "split_tasks.json").write_text(json.dumps(official))
    dev, train, test = (set(task_ids(tmp_path, "retail", s)) for s in ("dev", "train", "test"))
    assert len(dev) == DEV_TASKS["retail"]
    assert dev | train == set(official["train"])
    assert not dev & train
    assert test == set(official["test"])
    assert dev == set(task_ids(tmp_path, "retail", "dev"))
