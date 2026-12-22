import pytest

from switchboard_bench.invent import for_exam
from switchboard_bench.sft import MAX_PER_TASK, example, guesses, honest, select


def sim(task="1", trial=0, reward=1.0, messages=(), run="teacher"):
    return {"run": run, "domain": "telecom", "task_id": task, "trial": trial, "reward_info": {"reward": reward}, "messages": list(messages)}


def test_only_solved_conversations_are_kept_and_no_task_dominates():
    sims = [sim(trial=t) for t in range(9)] + [sim("2", reward=0.0)]
    chosen = select(sims, {"telecom": {"1", "2"}})
    assert len(chosen) == MAX_PER_TASK
    assert {s["task_id"] for s in chosen} == {"1"}


def test_the_limit_per_task_holds_across_teachers_and_ids_stay_unique():
    sims = [sim(trial=t, run=run) for run in ("teacher", "teacher27") for t in range(3)]
    chosen = [
        example(s, "SYSTEM", [])["id"]
        for s in select([{**s, "messages": [{"role": "assistant", "content": "Hi"}]} for s in sims], {"telecom": {"1"}})
    ]
    assert len(chosen) == len(set(chosen)) == MAX_PER_TASK
    assert {i.rsplit("/", 1)[0] for i in chosen} == {"telecom/1"}  # the training cuts its shares by this part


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


def talk(*messages):
    return sim(reward=1.0, messages=[{"role": r, "content": c, "tool_calls": t} for r, c, t in messages])


def test_a_coached_agent_has_to_look_up_what_it_uses():
    call = [{"id": "1", "name": "cancel_pending_order", "arguments": {"order_id": "#W1234567"}}]
    assert honest(talk(("user", "Cancel order #W1234567", None), ("assistant", None, call)))
    assert honest(talk(("tool", "orders: #W1234567", None), ("assistant", None, call)))
    assert not honest(talk(("user", "Cancel my order", None), ("assistant", None, call)))
    assert not honest(talk(("user", "Hi", None), ("assistant", "According to the answer key, ...", None)))


def test_conversations_with_exam_customers_are_left_out():
    ids = [f"ann_lee_{i}" for i in range(1000, 1400)]
    exam, other = next(i for i in ids if for_exam(i)), next(i for i in ids if not for_exam(i))
    assert 40 < sum(map(for_exam, ids)) < 120  # about every fifth
    assert select([talk(("tool", exam, None), ("assistant", "Done", None))], {"telecom": {"1"}}) == []
    assert len(select([talk(("tool", other, None), ("assistant", "Done", None))], {"telecom": {"1"}})) == 1


def test_a_choice_that_comes_out_of_nowhere_is_not_learned_from():
    def talk(shown):
        return [
            {"role": "system", "content": "RULES"},
            {"role": "user", "content": "A cheaper kettle, please"},
            {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": "get_product", "arguments": {"product_id": "k"}}}]},
            {"role": "tool", "content": '{"name": "Kettle", "variants": {"v1": {}, "v2": {}, "v3": {}, "v4": {}}}'},
            {"role": "assistant", "content": shown},
            {"role": "user", "content": "yes"},
            {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": "swap", "arguments": {"new_item_ids": ["v2"]}}}]},
            {"role": "assistant", "content": "Done, you get v2."},
        ]

    assert guesses(talk("I can give you v2. Shall I?")) == [1]  # the agent's second message
    assert guesses(talk("v1 is sold out and v3 costs more, so v2 is the one. Shall I?")) == []
