import pytest

from switchboard_bench.failures import GROUPS, TRANSFER, classify

CANCEL = {"name": "cancel_order", "arguments": {"order_id": "W1"}}
REFUND = {"name": "refund", "arguments": {"order_id": "W1", "amount": 5}}


def sim(*calls, last="Thanks, bye ###STOP###", **breakdown):
    messages = [{"role": "assistant", "content": None, "tool_calls": [c]} for c in calls]
    return {"messages": [*messages, {"role": "user", "content": last}], "reward_info": {"reward": 0, "reward_breakdown": breakdown}}


@pytest.mark.parametrize(
    ("conversation", "expected", "group"),
    [
        (sim(last="Yes, please go ahead. ###STOP###"), [CANCEL], "customer_left"),
        (sim(CANCEL, {"name": TRANSFER, "arguments": {}}), [CANCEL, REFUND], "gave_up"),
        (sim(CANCEL, DB=1.0, COMMUNICATE=0.0), [CANCEL], "not_told"),
        (sim(CANCEL, DB=0.0), [CANCEL, REFUND], "missing_action"),
        (sim({**CANCEL, "arguments": {"order_id": "W2"}}, DB=0.0), [CANCEL], "wrong_action"),
        (sim(CANCEL, ENV_ASSERTION=0.0), [CANCEL], "not_solved"),
        (sim({"name": "refund", "arguments": {"amount": 5.0, "order_id": "W1"}}, ENV_ASSERTION=0.0), [REFUND], "not_solved"),
    ],
)
def test_groups(conversation, expected, group):
    assert classify(conversation, expected) == group
    assert group in GROUPS


def test_lookups_and_the_customers_own_steps_are_not_missing_actions():
    expected = [CANCEL, {"name": "get_order", "arguments": {}}, {"name": "toggle_data", "arguments": {}, "requestor": "user"}]
    assert classify(sim(CANCEL, ENV_ASSERTION=0.0), expected) == "not_solved"
