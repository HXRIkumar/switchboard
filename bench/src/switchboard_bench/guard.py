"""What code can check before a tool call changes anything.

τ²-bench tells the agent a tool's name, description and parameters, not whether it changes data. A
tool counts as a change unless its name says it only reads, so an unknown tool is guarded.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from typing import Any

READ_PREFIXES = ("get_", "find_", "list_", "search_", "calculate", "think")
_IDENTIFIER = re.compile(r"^(?=.*\d)[#\w.-]{5,}$")  # one token with a digit in it, such as #W2378156 or credit_card_4421


def is_guarded(tool_name: str) -> bool:
    return not tool_name.startswith(READ_PREFIXES)


def _strings(value: Any) -> Iterable[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for v in value.values():
            yield from _strings(v)
    elif isinstance(value, list):
        for v in value:
            yield from _strings(v)


def unseen_identifiers(arguments: dict[str, Any], seen: Iterable[str]) -> list[str]:
    """Identifiers in a call that never appeared in the conversation or a tool result: the model made them up."""
    haystack = "\n".join(seen).lower()
    return [s for s in _strings(arguments) if _IDENTIFIER.match(s) and s.lower().lstrip("#") not in haystack]


def repeats(name: str, arguments: dict[str, Any], done: Iterable[tuple[str, dict[str, Any]]]) -> bool:
    """The same change was already made in this conversation."""
    key = json.dumps(arguments, sort_keys=True)
    return any(name == n and key == json.dumps(a, sort_keys=True) for n, a in done)


def same(one: dict, other: dict) -> bool:
    """Equal arguments. Items that are returned or swapped together may be listed in any order."""

    def plain(arguments: dict) -> str:
        rest = {k: v for k, v in arguments.items() if k not in ("item_ids", "new_item_ids")}
        items, new = arguments.get("item_ids") or [], arguments.get("new_item_ids")
        return json.dumps([rest, sorted(zip(items, new, strict=False)) if new else sorted(items)], sort_keys=True)

    return plain(one) == plain(other)
