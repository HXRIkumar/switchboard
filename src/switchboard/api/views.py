"""Read models: turn what the runtime stores into what the screens show.

Everything here is a pure function of stored data (run records, run events, the two Fernhill
systems, memory). The API never keeps its own copy of state, so a restart loses nothing and
the numbers on the dashboard can always be recomputed from the records.
"""

from __future__ import annotations

import dataclasses
import inspect
import json
import re
from collections import Counter
from pathlib import Path
from typing import Any

from fernhill.errors import DomainError

TERMINAL_EVENTS = frozenset({"run.finished", "run.error"})
RESOLVED_OUTCOMES = frozenset({"answered", "action_taken"})
EVAL_RUN_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")


async def resolve(value: Any) -> Any:
    """The runtime's stores may be sync or async (SQLite or aiosqlite); callers should not care."""
    return await value if inspect.isawaitable(value) else value


def as_dict(record: Any) -> dict[str, Any]:
    if isinstance(record, dict):
        return record
    if dataclasses.is_dataclass(record) and not isinstance(record, type):
        return dataclasses.asdict(record)
    if hasattr(record, "model_dump"):
        return record.model_dump()
    raise TypeError(f"cannot serialise {type(record).__name__}")


def terminal_seq(events: list[dict]) -> int | None:
    """The seq of the event that ended the run, or None while it is still running."""
    return next((e["seq"] for e in reversed(events) if e.get("type") in TERMINAL_EVENTS), None)


def fold_run(run_id: str, events: list[dict]) -> dict[str, Any]:
    """The run's state so far, rebuilt from its events, in the shape of a RunRecord.

    A run that is still going has no record yet, and a page opened mid-run needs something to
    draw before the stream catches up. Events are the durable log, so folding them gives the
    same answer whether the run is live, finished or was interrupted by a crash.
    """
    view: dict[str, Any] = {
        "run_id": run_id,
        "status": "running",
        "tool_calls": [],
        "llm_calls": [],
        "guardrails": [],
        "retrieved": [],
        "citations": [],
        "triage": {},
    }
    started_tools: dict[str, dict] = {}
    for event in events:
        kind = event.get("type")
        payload = {k: v for k, v in event.items() if k not in ("seq", "ts", "run_id", "type")}
        if kind == "run.started":
            view.update(conversation_id=payload.get("conversation_id"), turn=payload.get("turn"), started_at=event.get("ts"))
        elif kind == "triage.result":
            view["triage"] = payload
        elif kind == "retrieval.result":
            view["retrieved"] = [c["chunk_id"] for c in payload.get("candidates", []) if c.get("selected")]
        elif kind == "tool.started":
            started_tools[payload.get("call_id", "")] = payload
        elif kind == "tool.finished":
            view["tool_calls"].append({**started_tools.pop(payload.get("call_id", ""), {}), **payload})
        elif kind == "llm.call":
            view["llm_calls"].append(payload)
        elif kind == "guardrail.result":
            view["guardrails"].append(payload)
        elif kind == "draft.created":
            view["revisions"] = max(view.get("revisions", 0), int(payload.get("revision") or 0))
        elif kind == "approval.requested":
            view["escalation"] = {k: payload.get(k) for k in ("ticket_id", "queue", "priority", "reason_code", "summary", "approval_id")}
        elif kind == "message.final":
            view.update(reply=payload.get("text"), citations=payload.get("citations") or [])
        elif kind == "run.finished":
            view.update({k: payload[k] for k in ("status", "outcome", "duration_ms", "cost_usd", "input_tokens", "cached_tokens", "output_tokens") if k in payload})
        elif kind == "run.error":
            view.update(status="failed", outcome="failed", error=payload.get("message"))
    # Tools that started and never reported back are the interesting ones after a crash.
    view["tool_calls"].extend({**call, "ok": None} for call in started_tools.values())
    if "cost_usd" not in view:
        for field in ("cost_usd", "input_tokens", "cached_tokens", "output_tokens"):
            view[field] = sum(call.get(field) or 0 for call in view["llm_calls"])
    return view


def percentile(values: list[float], q: float) -> float | None:
    """Linear interpolation between closest ranks, the same definition numpy uses by default."""
    if not values:
        return None
    ordered = sorted(values)
    position = (len(ordered) - 1) * q
    low = int(position)
    high = min(low + 1, len(ordered) - 1)
    return ordered[low] + (ordered[high] - ordered[low]) * (position - low)


def compute_stats(runs: list[dict[str, Any]]) -> dict[str, Any]:
    """Headline numbers over finished runs, grouped by conversation.

    A conversation counts as resolved automatically only when its latest run answered or acted
    and no run in it was ever handed to a person. A conversation that is waiting on the
    customer, abstained or was refused is neither resolved nor escalated, so the two rates do
    not have to add up to one and neither flatters the agent.
    """
    finished = [r for r in runs if r.get("status") in ("completed", "waiting_approval", "failed")]
    by_conversation: dict[str, list[dict]] = {}
    for run in sorted(finished, key=lambda r: r.get("turn") or 0):
        by_conversation.setdefault(run["conversation_id"], []).append(run)
    total = len(by_conversation)
    escalated = sum(1 for turns in by_conversation.values() if any(_escalated(t) for t in turns))
    resolved = sum(1 for turns in by_conversation.values() if turns[-1].get("outcome") in RESOLVED_OUTCOMES and not any(_escalated(t) for t in turns))
    durations = [float(r["duration_ms"]) for r in finished if r.get("duration_ms") is not None]
    cost = sum(float(r.get("cost_usd") or 0.0) for r in finished)
    return {
        "conversations": total,
        "runs": len(finished),
        "automated_resolution_rate": resolved / total if total else None,
        "escalation_rate": escalated / total if total else None,
        "latency_p50_ms": percentile(durations, 0.50),
        "latency_p95_ms": percentile(durations, 0.95),
        "mean_cost_per_conversation_usd": cost / total if total else None,
        "outcomes": dict(Counter(turns[-1].get("outcome") or "unknown" for turns in by_conversation.values())),
    }


def _escalated(run: dict[str, Any]) -> bool:
    return run.get("outcome") == "escalated" or bool(run.get("escalation"))


async def customer_panel(email: str, *, commerce: Any, helpdesk: Any, memory: Any | None) -> dict[str, Any]:
    """What a specialist needs beside the thread: who this is, what they bought, what we know.

    Each section comes from a different system and each can fail on its own. A commerce outage
    must not blank the whole conversation page, so a failed section is left empty and named in
    `unavailable`. An unknown customer is not a failure: the sections are simply empty.
    """
    panel: dict[str, Any] = {"profile": None, "loyalty": None, "recent_orders": [], "notes": [], "memory": {"facts": [], "episodes": []}, "unavailable": []}

    async def section(name: str, call: Any) -> Any:
        try:
            return await resolve(call())
        except DomainError as error:
            if error.code != "CUSTOMER_NOT_FOUND":
                panel["unavailable"].append(name)
        except Exception:  # noqa: BLE001 - a transport failure in one source must not fail the page
            panel["unavailable"].append(name)
        return None

    panel["profile"] = await section("profile", lambda: commerce.get_customer_by_email(email))
    panel["loyalty"] = await section("loyalty", lambda: commerce.get_loyalty(email))
    orders = await section("recent_orders", lambda: commerce.list_orders(email, limit=5))
    panel["recent_orders"] = (orders or {}).get("orders", [])
    context = await section("notes", lambda: helpdesk.get_customer_context(email))
    panel["notes"] = (context or {}).get("notes", [])
    if panel["profile"] is None and context and context.get("contact"):
        panel["profile"] = context["contact"]
    if memory is not None:
        facts = await section("memory", lambda: memory.facts(email))
        recalled = await section("memory", lambda: memory.recall(email))
        episodes = getattr(recalled, "episodes", None) or []
        panel["memory"] = {"facts": facts or [], "episodes": [e if isinstance(e, dict) else as_dict(e) for e in episodes]}
        panel["unavailable"] = list(dict.fromkeys(panel["unavailable"]))
    return panel


def customer_name(profile: dict[str, Any] | None) -> str | None:
    if not profile:
        return None
    return profile.get("name") or " ".join(part for part in (profile.get("first_name"), profile.get("last_name")) if part) or None


def list_eval_runs(results_dir: Path) -> list[dict[str, Any]]:
    """One summary per `<run_id>/results.json`, newest first. Unreadable files are skipped.

    `latest.json` is a copy of one of the runs, so it is not listed separately.
    """
    runs = []
    for path in results_dir.glob("*/results.json"):
        result = _read_json(path)
        if not isinstance(result, dict):
            continue
        runs.append(
            {
                "id": str(result.get("run_id") or path.parent.name),
                "created_at": result.get("created_at"),
                "git_sha": result.get("git_sha"),
                "mode": result.get("mode"),
                "model": result.get("agent_model"),
                "n_cases": result.get("n_cases"),
                "trials": result.get("trials"),
                "metrics": result.get("metrics") or {},
            }
        )
    return sorted(runs, key=lambda r: (r["created_at"] or "", r["id"]), reverse=True)


def read_eval_run(results_dir: Path, run_id: str) -> dict[str, Any] | None:
    """The full results of one run; `latest` names the most recent. None when there is no such run."""
    if not EVAL_RUN_ID.fullmatch(run_id) or ".." in run_id:
        return None  # the id becomes a path segment, so anything that is not a plain name is refused
    path = results_dir / "latest.json" if run_id == "latest" else results_dir / run_id / "results.json"
    result = _read_json(path)
    return result if isinstance(result, dict) else None


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return None
