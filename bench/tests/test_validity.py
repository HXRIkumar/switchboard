import pytest

from switchboard_bench.validity import problem

TOOLS = {
    "cancel": {
        "type": "object",
        "required": ["order_id"],
        "properties": {
            "order_id": {"type": "string"},
            "reason": {"type": "string", "enum": ["mistake", "unwanted"]},
            "items": {"type": "array", "items": {"type": "integer"}},
            "note": {"anyOf": [{"type": "string"}, {"type": "null"}]},
        },
    }
}


@pytest.mark.parametrize(
    ("arguments", "expected"),
    [
        ({"order_id": "W1", "reason": "mistake", "items": [1], "note": None}, None),
        ({"reason": "mistake"}, "arguments: order_id is missing"),
        ({"order_id": 7}, "arguments.order_id: wrong type"),
        ({"order_id": "W1", "force": True}, "arguments: force is not a parameter"),
        ({"order_id": "W1", "reason": "bored"}, "arguments.reason: not an allowed value"),
        ({"order_id": "W1", "items": [True]}, "arguments.items[0]: wrong type"),
        ({"order_id": "W1", "note": 3}, "arguments.note: wrong type"),
    ],
)
def test_calls(arguments, expected):
    assert problem({"name": "cancel", "arguments": arguments}, TOOLS) == expected


def test_a_tool_that_does_not_exist():
    assert problem({"name": "refund", "arguments": {}}, TOOLS) == "unknown tool"
