"""How many of a model's tool calls could be carried out as written.

The same rules as Conduit's check: the tool exists, required arguments are there, nothing is invented,
and types and allowed values fit. The benchmark has parsed the arguments already, so an answer that was
not JSON at all shows up as a broken conversation, not here.
"""

from __future__ import annotations

from typing import Any

TYPES = {"string": str, "boolean": bool, "integer": int, "number": (int, float), "array": list, "object": dict, "null": type(None)}


def violation(schema: dict[str, Any], value: Any, at: str = "arguments") -> str | None:
    if "anyOf" in schema:
        problems = [violation(s, value, at) for s in schema["anyOf"]]
        return None if None in problems else problems[0]
    if "$ref" in schema:
        return None  # nested models are checked by the tool itself
    if "enum" in schema and value not in schema["enum"]:
        return f"{at}: not an allowed value"
    kinds = schema.get("type")
    kinds = [kinds] if isinstance(kinds, str) else kinds or []
    if kinds and not any(isinstance(value, TYPES[k]) and not (isinstance(value, bool) and k in {"integer", "number"}) for k in kinds):
        return f"{at}: wrong type"
    if isinstance(value, dict):
        known = schema.get("properties") or {}
        if missing := [n for n in schema.get("required") or [] if n not in value]:
            return f"{at}: {missing[0]} is missing"
        for name, v in value.items():
            if name not in known:
                if known:
                    return f"{at}: {name} is not a parameter"
            elif problem := violation(known[name], v, f"{at}.{name}"):
                return problem
    if isinstance(value, list) and "items" in schema:
        for i, v in enumerate(value):
            if problem := violation(schema["items"], v, f"{at}[{i}]"):
                return problem
    return None


def problem(call: dict[str, Any], tools: dict[str, dict[str, Any]]) -> str | None:
    if call["name"] not in tools:
        return "unknown tool"
    return violation(tools[call["name"]], call["arguments"])
