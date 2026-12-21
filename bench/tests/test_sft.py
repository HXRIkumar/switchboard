import pytest

from switchboard_bench.sft import MAX_PER_TASK, example, select


def sim(task="1", trial=0, reward=1.0, messages=()):
    return {"domain": "telecom", "task_id": task, "trial": trial, "reward_info": {"reward": reward}, "messages": list(messages)}


def test_only_solved_conversations_are_kept_and_no_task_dominates():
    sims = [sim(trial=t) for t in range(9)] + [sim("2", reward=0.0)]
    chosen = select(sims, {"telecom": {"1", "2"}})
    assert len(chosen) == MAX_PER_TASK
    assert {s["task_id"] for s in chosen} == {"1"}


def test_a_task_outside_the_training_split_stops_everything():
    with pytest.raises(ValueError, match="not a training task"):
        select([sim("7")], {"telecom": {"1"}})


def test_the_student_sees_what_the_agent_saw():
    call = {"id": "a", "name": "toggle_data", "arguments": {}}
    messages = [
        {"role": "assistant", "content": "Hi!"},
        {"role": "user", "content": "No data"},
        {"role": "assistant", "content": None, "tool_calls": [{"id": "b", "name": "get_line", "arguments": {"id": "L1"}}]},
        {"role": "tool", "content": "active", "requestor": "assistant"},
        {"role": "assistant", "content": "Toggle your data."},
        {"role": "user", "content": None, "tool_calls": [call]},
        {"role": "tool", "content": "data is on", "requestor": "user"},
        {"role": "user", "content": "It works, bye"},
    ]
    got = example(sim(messages=messages), "SYSTEM", [])["messages"]
    assert [m["role"] for m in got] == ["system", "assistant", "user", "assistant", "tool", "assistant"]
    assert "data is on" not in str(got)
