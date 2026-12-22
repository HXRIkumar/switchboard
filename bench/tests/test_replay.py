from switchboard_bench.replay import questions, summary


def test_every_turn_is_asked_with_what_was_there_before_it():
    call = {"id": "a", "name": "get_order", "arguments": {"order_id": "#W1"}}
    messages = [
        {"role": "assistant", "content": "Hi! How can I help?"},
        {"role": "user", "content": "Where is my order?"},
        {"role": "assistant", "content": None, "tool_calls": [call]},
        {"role": "tool", "id": "a", "content": "shipped", "requestor": "assistant"},
        {"role": "assistant", "content": "On its way."},
        {"role": "user", "content": None, "tool_calls": [{"id": "b", "name": "restart_phone", "arguments": {}}]},
        {"role": "tool", "id": "b", "content": "done", "requestor": "user"},
        {"role": "user", "content": "Thanks"},
    ]
    asked = questions({"messages": messages})
    assert [m["role"] for m in asked[0]] == ["assistant", "user"]  # the greeting is not asked for
    assert [m["role"] for m in asked[1]] == ["assistant", "user", "assistant", "tool"]
    assert asked[1][2]["tool_calls"][0]["function"] == {"name": "get_order", "arguments": '{"order_id": "#W1"}'}
    assert len(asked) == 2


def test_failed_answers_are_counted_and_not_timed():
    s = summary(2, 1, [(1.0, None, 10), (3.0, None, 30), (300.0, "TimeoutError: ", 0)], 10.0)
    assert (s["answers"], s["failed"], s["p95"], s["answers_per_second"]) == (3, 1, 3.0, 0.2)
