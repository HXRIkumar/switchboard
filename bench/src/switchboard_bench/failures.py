"""Sorts failed conversations by what went wrong, using only what the benchmark recorded.

The groups are checked in order, and a conversation lands in the first that fits. They describe what
happened, not whose fault it was: a customer who hangs up early is the simulator's mistake.
"""

from __future__ import annotations

import json
import re
from typing import Any

from switchboard_bench.guard import is_guarded

TRANSFER = "transfer_to_human_agents"
AGREES = re.compile(r"\b(yes|go ahead|please (go|proceed|submit|cancel|update|change|exchange|do|use|return|process|book|add))\b", re.I)

GROUPS = {
    "customer_left": "The customer agreed to an action and ended the conversation in the same message",
    "gave_up": "Handed over to a person instead of solving it",
    "not_told": "Every change was right, but the customer was not told something they had to be",
    "missing_action": "A required change was not made",
    "wrong_action": "A change was made that should not have been, or with the wrong details",
    "not_solved": "All expected changes were made and the problem was still there",
}


def _changes(calls: list[dict[str, Any]]) -> set[str]:
    def plain(value: Any) -> Any:
        if isinstance(value, dict):
            return {k: plain(v) for k, v in value.items()}
        if isinstance(value, list):
            return sorted((plain(v) for v in value), key=str)
        return float(value) if isinstance(value, int) and not isinstance(value, bool) else value

    return {json.dumps([c["name"], plain(c["arguments"])], sort_keys=True) for c in calls if is_guarded(c["name"]) and c["name"] != TRANSFER}


def classify(sim: dict[str, Any], expected_actions: list[dict[str, Any]]) -> str:
    said = [m for m in sim["messages"] if m["role"] in {"assistant", "user"} and m.get("content")]
    calls = [c for m in sim["messages"] if m["role"] == "assistant" for c in m.get("tool_calls") or []]
    expected = _changes([a for a in expected_actions if a.get("requestor", "assistant") == "assistant"])
    done = _changes(calls)
    if said and said[-1]["role"] == "user" and "###STOP###" in said[-1]["content"] and AGREES.search(said[-1]["content"]) and expected - done:
        return "customer_left"
    if any(c["name"] == TRANSFER for c in calls) and TRANSFER not in {a["name"] for a in expected_actions}:
        return "gave_up"
    parts = (sim.get("reward_info") or {}).get("reward_breakdown") or {}
    if parts.get("DB") == 1 and any(v < 1 for k, v in parts.items() if k in {"COMMUNICATE", "NL_ASSERTION"}):
        return "not_told"
    if expected - done and not done - expected:
        return "missing_action"
    if done - expected:
        return "wrong_action"
    return "not_solved"
