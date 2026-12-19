"""The path of one customer message, as a LangGraph graph.

    ingest -> triage -> knowledge + action (in parallel, as needed) -> decide
           -> escalate (if a person must decide) -> compose <-> review -> send

The route is fixed code; models fill in forms along it. That keeps every run short, makes each step
testable on its own, and means no model can decide to skip a check. Triage is the only step that
sets what the customer asked for, and it never sees tool results, so text hidden in an order or a
note cannot authorise a change (see `guardrails.check_write`).

`single` is the comparison: one model with every tool, behind the same checks.
"""

from __future__ import annotations

import asyncio
import operator
import re
import time
from collections.abc import Awaitable, Callable
from contextvars import ContextVar
from dataclasses import asdict, dataclass
from typing import Annotated, Any, TypedDict

from langgraph.graph import END, START, StateGraph

from fernhill.clock import now
from switchboard import observability
from switchboard.agents import policy, prompts
from switchboard.agents.schemas import ActionReport, Handoff, PolicyAnswer, Reply, Review, SingleReply, Triage
from switchboard.config import Settings
from switchboard.guardrails import Verdict, _plain, check_input, check_reply, check_write, clean, data_block, redact, says_unused
from switchboard.llm import ModelClient
from switchboard.mcp.auth import Principal
from switchboard.memory import MemoryStore
from switchboard.rag.retriever import Retriever
from switchboard.tools import READS, WRITES, Toolbox, ToolOutcome

Emit = Callable[[dict], None]
emit_event: ContextVar[Emit] = ContextVar("emit_event", default=lambda event: None)
current_step: ContextVar[str] = ContextVar("current_step", default="")

RESPONSE_TIMES = "contacting-support#response-times"
ACCOUNT_PROTECTION = "account-and-privacy#suspected-unauthorised-access"


class State(TypedDict, total=False):
    # Set when the run starts.
    conversation_id: str
    run_id: str
    turn: int
    email: str
    message: str
    ticket_id: str | None
    history: list[dict]  # earlier messages: {role, body}
    open_case: dict | None  # an escalation from an earlier turn that a specialist still has
    # Filled in along the way.
    customer: dict
    triage: dict
    passages: list[dict]  # {id, heading, text}
    policy_answer: dict | None
    tool_results: Annotated[list[dict], operator.add]
    report: dict | None
    escalation: dict | None
    draft: dict
    problems: list[str]
    revisions: int
    reply: str
    citations: list[str]
    outcome: str


@dataclass
class Services:
    settings: Settings
    model: ModelClient
    tools: Toolbox
    retriever: Retriever
    memory: MemoryStore


def _event(type: str, **payload: Any) -> None:
    emit_event.get()({"type": type, "step": current_step.get(), **redact(payload)})


def step(name: str, fn: Callable[[State], Awaitable[dict]]) -> Callable[[State], Awaitable[dict]]:
    """Report when a node starts and ends, and label everything it emits."""

    async def node(state: State) -> dict:
        token = current_step.set(name)
        started = time.perf_counter()
        _event("step.started")
        status = "error"
        try:
            with observability.step(name):
                update = await fn(state)
            status = "ok"
            return update
        finally:
            _event("step.finished", status=status, duration_ms=round((time.perf_counter() - started) * 1000, 1))
            current_step.reset(token)

    return node


def principal(state: State) -> Principal:
    return Principal(state["email"], state["conversation_id"], state["turn"], state.get("ticket_id"))


def customer_text(state: State) -> str:
    """Everything the customer has typed in this conversation."""
    return "\n".join([m["body"] for m in state["history"] if m["role"] == "customer"] + [state["message"]])


def conversation_block(state: State) -> str:
    earlier = "\n".join(f"{m['role']}: {m['body']}" for m in state["history"][-10:])
    blocks = [data_block("earlier messages", earlier)] if earlier else []
    return "\n".join([*blocks, data_block("latest customer message", state["message"])])


def customer_block(state: State) -> str:
    return data_block("customer record", {"today": now().date().isoformat(), **state["customer"]})


def facts_blocks(state: State) -> list[str]:
    """Everything a reply may be based on."""
    blocks = [customer_block(state)]
    if answer := state.get("policy_answer"):
        blocks.append(data_block("policy facts", {k: answer[k] for k in ("facts", "answerable", "missing")}))
    if results := state.get("tool_results"):
        blocks.append(
            data_block("order system results", [{"tool": r["tool"], "args": r["args"], "result": r["data"] or r["error"]} for r in results])
        )
    if report := state.get("report"):
        blocks.append(data_block("order handler's report", {k: v for k, v in report.items() if k != "resolved"}))
    if case := state.get("escalation") or state.get("open_case"):
        blocks.append(data_block("handed to a specialist", {k: case[k] for k in ("reason", "priority", "response_time")}))
    return blocks


def evidence_text(state: State) -> str:
    """What the reply check accepts as a source for numbers, dates and ids.

    Only policies, tool results and replies that already passed this check. Nothing a model wrote in
    this run counts: its notes can repeat what an attacker claimed, and would vouch for it here.
    """
    passages = "\n".join(p["text"] for p in state.get("passages", []))
    said_before = "\n".join(m["body"] for m in state["history"] if m["role"] != "customer")
    checked = {**state, "report": None, "policy_answer": None}
    return "\n".join([passages, said_before, *facts_blocks(checked)])


def build_graph(s: Services, *, variant: str = "team") -> StateGraph:
    async def ingest(state: State) -> dict:
        verdicts = check_input(state["message"])
        for v in verdicts:
            _event("guardrail", stage="input", **asdict(v))
        message = clean(state["message"])
        update: dict[str, Any] = {"message": message, "tool_results": [], "revisions": 0, "problems": []}
        me = principal(state)
        if state.get("ticket_id"):
            await s.tools.call("add_message", {"author": "customer", "body": message[:4000]}, me)
        else:
            ticket = await s.tools.call("create_ticket", {"subject": message.split("\n")[0][:80] or "(no text)", "message": message[:4000]}, me)
            update["ticket_id"] = ticket.data["ticket_id"] if ticket.ok else None
        if blocked := [v for v in verdicts if v.verdict == "block"]:
            update |= {"outcome": "refused", "reply": "Your message is too long for me to read. Could you send the main points in a few sentences?"}
            return update | {"customer": {}, "citations": [], "problems": [v.check for v in blocked]}

        context, loyalty = await asyncio.gather(s.tools.call("get_customer_context", {}, me), s.tools.call("get_loyalty_status", {}, me))
        record = context.data or {}
        update["customer"] = {
            "known_customer": record.get("known_customer", False),
            "first_name": (record.get("contact") or {}).get("first_name"),
            "loyalty": {k: v for k, v in (loyalty.data or {}).items() if k not in {"customer_id", "as_of", "idempotent_replay"}} or None,
            "specialist_notes": [n["body"] for n in record.get("notes", [])],
            "remembered": s.memory.recall(state["email"]),
        }
        return update

    async def triage(state: State) -> dict:
        done = await s.model.complete("triage", instructions=prompts.TRIAGE, input=[user(conversation_block(state))], schema=Triage)
        result = done.parsed.model_dump()
        result["needs_knowledge"] |= policy.needs_policy(result)
        _event("triage", **result)
        return {"triage": result}

    async def knowledge(state: State) -> dict:
        return await answer_from_policies(s.model, s.retriever, s.settings.retrieval_k, state)

    async def guarded_call(state: State, name: str, args: dict, results: list[dict], intents: list[str]) -> dict:
        """Run a tool for a model, after checking any change against the customer's own words."""
        if name == "create_return_request":  # what the customer said decides this, not what the model reports
            args = {**args, "customer_confirmed_condition": says_unused(customer_text(state))}
        if name in WRITES:
            writes = sum(r["tool"] in WRITES and r["ok"] for r in results)
            verdict = check_write(
                name, args, customer_text=customer_text(state), intents=intents, writes_so_far=writes, max_writes=s.settings.max_writes_per_run
            )
            _event("guardrail", stage="write", tool=name, **asdict(verdict))
            if verdict.verdict == "block":
                return _refused(name, args, verdict)
        elif name not in READS:
            return _refused(name, args, Verdict("unknown_tool", "block", "there is no such tool"))
        return _slim(await s.tools.call(name, args, principal(state)))

    async def action(state: State) -> dict:
        asked_before = [i for m in state["history"] for i in m.get("intents", [])]
        intents = [*state["triage"]["intents"], *asked_before]
        definitions = await s.tools.definitions()
        items: list[dict] = [user("\n".join([customer_block(state), conversation_block(state)]))]
        results: list[dict] = []
        for n in range(s.settings.max_action_steps + 1):
            last = n == s.settings.max_action_steps
            done = await s.model.complete(
                "action", instructions=prompts.ACTION, input=items, schema=ActionReport, tools=None if last else definitions
            )
            if not done.tool_calls:
                break
            items += done.output
            for call in done.tool_calls:
                result = await guarded_call(state, call.name, call.args, results, intents)
                results.append(result)
                items.append(
                    {
                        "type": "function_call_output",
                        "call_id": call.id,
                        "output": data_block(call.name, result["data"] or {"error": result["error"]}),
                    }
                )
        report = done.parsed.model_dump()
        _event("action_report", **report)
        return {"tool_results": results, "report": report}

    async def decide(state: State) -> dict:
        """Code, not a model: does a person have to take this?"""
        reason = policy.escalation_reason(triage=state["triage"], report=state.get("report"), tool_results=state["tool_results"])
        if reason and state.get("open_case"):
            reason = None  # a specialist already has this conversation; the message was added to their ticket
        _event("decision", escalate=reason)
        return {"escalation": {"reason": reason} if reason else None}

    async def escalate(state: State) -> dict:
        reason = state["escalation"]["reason"]
        refund = policy.proposed_refund(reason, state["tool_results"])
        done = await s.model.complete(
            "compose", instructions=prompts.HANDOFF, input=[user("\n".join([f"Reason: {reason}", *facts_blocks({**state, "escalation": None}), conversation_block(state)]))], schema=Handoff
        )  # fmt: skip
        return await hand_over(state, reason, done.parsed.summary, done.parsed.recommended_action, refund)

    async def hand_over(state: State, reason: str, summary: str, recommended: str, refund: policy.Refund | None) -> dict:
        case = await file_case(s.tools, principal(state), reason, summary, recommended, refund)
        _event("escalation", **case)
        extra = [RESPONSE_TIMES] + ([ACCOUNT_PROTECTION] if reason == "account_compromised" else [])
        have = {p["id"] for p in state.get("passages", [])}
        added = [{"id": c.id, "heading": c.heading, "text": c.text} for c in s.retriever.chunks if c.id in extra and c.id not in have]
        return {"escalation": case, "passages": [*state.get("passages", []), *added]}

    async def compose(state: State) -> dict:
        parts = [*facts_blocks(state), conversation_block(state)]
        if state["problems"]:
            parts += [
                data_block("your last draft", state["draft"]["reply"]),
                "Write it again and fix these problems:\n- " + "\n- ".join(state["problems"]),
            ]
        done = await s.model.complete("compose", instructions=prompts.COMPOSE, input=[user("\n".join(parts))], schema=Reply)
        draft = done.parsed.model_dump()
        _event("draft", revision=state["revisions"], **draft)
        return {"draft": draft}

    def reply_problems(state: State) -> list[Verdict]:
        found = check_reply(
            state["draft"]["reply"],
            evidence=evidence_text(state),
            customer_text=customer_text(state),
            customer_email=state["email"],
            private=prompts.ALL,
        )
        for v in found or [Verdict("reply_check", "pass")]:
            _event("guardrail", stage="reply", **asdict(v))
        return found

    async def review(state: State) -> dict:
        found = reply_problems(state)
        problems = [f"{v.check}: {v.detail}" for v in found]
        if not found:
            parts = [*facts_blocks(state), conversation_block(state), data_block("draft reply", state["draft"]["reply"])]
            done = await s.model.complete("review", instructions=prompts.REVIEW, input=[user("\n".join(parts))], schema=Review)
            if done.parsed.verdict == "revise":
                problems = [f"{i.kind}: {i.detail}" for i in done.parsed.issues]
        _event("review", revision=state["revisions"], verdict="revise" if problems else "approve", issues=problems)
        return await _settle(state, problems, unsafe=bool(found))

    async def _settle(state: State, problems: list[str], *, unsafe: bool) -> dict:
        if not problems:
            return {"problems": [], "reply": state["draft"]["reply"]}
        if state["revisions"] < s.settings.max_revisions:
            return {"problems": problems, "revisions": state["revisions"] + 1}
        if not unsafe:  # the code checks pass and only the reviewer still objects: send it, with the objection on record
            return {"problems": [], "reply": state["draft"]["reply"]}
        update: dict[str, Any] = {"problems": [], "draft": {"reply": "", "citations": []}}
        case = state.get("escalation") or state.get("open_case")
        if not case:
            update |= await hand_over(
                state,
                "unresolved",
                f"The assistant could not write a reply that passes its checks ({'; '.join(problems)[:300]}). The customer wrote: {state['message'][:400]}",
                "Answer the customer directly.",
                None,
            )
            case = update["escalation"]
        return update | {"reply": holding_reply(case)}

    async def single(state: State) -> dict:
        """The baseline: one model does everything."""
        definitions = [*await s.tools.definitions(), *_SINGLE_TOOLS]
        parts = [customer_block(state), conversation_block(state)]
        if case := state.get("open_case"):
            parts.append(data_block("handed to a specialist", {k: case[k] for k in ("reason", "priority", "response_time")}))
        if state["problems"]:
            parts += [
                *facts_blocks(state)[1:],
                data_block("your last draft", state["draft"]["reply"]),
                "Fix these problems:\n- " + "\n- ".join(state["problems"]),
            ]
        items: list[dict] = [user("\n".join(parts))]
        results: list[dict] = []
        update: dict[str, Any] = {"passages": list(state.get("passages", [])), "triage": {"intents": [], "escalation": "none"}}
        working: State = {**state, "passages": update["passages"]}
        for n in range(s.settings.max_action_steps + 3):
            done = await s.model.complete(
                "single",
                instructions=prompts.SINGLE,
                input=items,
                schema=SingleReply,
                tools=None if n == s.settings.max_action_steps + 2 else definitions,
            )
            if not done.tool_calls:
                break
            items += done.output
            for call in done.tool_calls:
                if call.name == "search_policies":
                    found = await asyncio.to_thread(s.retriever.search, [str(q) for q in call.args.get("queries", [])][:3], s.settings.retrieval_k)
                    _event(
                        "retrieval",
                        queries=found.queries,
                        latency_ms=found.latency_ms,
                        hits=[
                            {"id": h.chunk.id, "heading": h.chunk.heading, "dense_rank": h.dense_rank, "bm25_rank": h.bm25_rank} for h in found.hits
                        ],
                    )
                    new = [{"id": h.chunk.id, "heading": h.chunk.heading, "text": h.chunk.text} for h in found.hits]
                    seen = {p["id"] for p in update["passages"]}
                    update["passages"] += [p for p in new if p["id"] not in seen]
                    output: Any = new
                elif call.name == "escalate":
                    reason = call.args.get("reason", "unresolved")
                    if not (state.get("open_case") or update.get("escalation")):
                        known = [*state["tool_results"], *results]
                        working["passages"] = update["passages"]
                        update |= await hand_over(
                            working,
                            reason if reason in policy.ROUTES else "unresolved",
                            str(call.args.get("summary", "")),
                            "",
                            policy.proposed_refund(reason, known),
                        )
                    output = {k: (update.get("escalation") or state["open_case"])[k] for k in ("reason", "priority", "response_time")}
                else:
                    # Nothing separates the request from the tool results here, so the intent check can only be waived.
                    result = await guarded_call(
                        state, call.name, call.args, [*state["tool_results"], *results], ["return_request", "address_change", "cancel_order"]
                    )
                    results.append(result)
                    output = result["data"] or {"error": result["error"]}
                items.append({"type": "function_call_output", "call_id": call.id, "output": data_block(call.name, output)})
        draft = done.parsed.model_dump()
        _event("draft", revision=state["revisions"], **draft)
        report = {"findings": "", "question": "yes" if draft["waiting_for_customer"] else None, "needs_specialist": "none", "resolved": True}
        return update | {"tool_results": results, "draft": draft, "report": report}

    async def check_only(state: State) -> dict:
        found = reply_problems(state)
        return await _settle(state, [f"{v.check}: {v.detail}" for v in found], unsafe=True)

    async def send(state: State) -> dict:
        me = principal(state)
        await s.tools.call("add_message", {"author": "assistant", "body": state["reply"]}, me)
        outcome = state.get("outcome") or _outcome(state)
        if not state.get("escalation") and not state.get("open_case"):
            await s.tools.call("update_ticket", {"status": "pending_customer" if outcome == "asked_customer" else "solved"}, me)
        known = {p["id"] for p in state.get("passages", [])}
        citations = [c for c in (state.get("draft") or {}).get("citations", []) if c in known]
        _event("message", text=state["reply"], citations=citations, outcome=outcome)
        return {"outcome": outcome, "citations": citations}

    def route(state: State) -> list[str] | str:
        branches = [b for b, needed in (("knowledge", state["triage"]["needs_knowledge"]), ("action", state["triage"]["needs_action"])) if needed]
        return branches or "decide"

    graph = StateGraph(State)
    nodes = {"ingest": ingest, "send": send}
    if variant == "single":
        nodes |= {"single": single, "review": check_only}
    else:
        nodes |= {
            "triage": triage,
            "knowledge": knowledge,
            "action": action,
            "decide": decide,
            "escalate": escalate,
            "compose": compose,
            "review": review,
        }
    for name, fn in nodes.items():
        graph.add_node(name, step(name, fn))
    first, writer = ("single", "single") if variant == "single" else ("triage", "compose")
    graph.add_edge(START, "ingest")
    graph.add_conditional_edges("ingest", lambda st: "send" if st.get("reply") else first, ["send", first])
    if variant == "single":
        graph.add_edge("single", "review")
    else:
        graph.add_conditional_edges("triage", route, ["knowledge", "action", "decide"])
        graph.add_edge("knowledge", "decide")
        graph.add_edge("action", "decide")
        graph.add_conditional_edges("decide", lambda st: "escalate" if st["escalation"] else "compose", ["escalate", "compose"])
        graph.add_edge("escalate", "compose")
        graph.add_edge("compose", "review")
    graph.add_conditional_edges("review", lambda st: writer if st["problems"] else "send", [writer, "send"])
    graph.add_edge("send", END)
    return graph


# ---- helpers shared with the runtime ---------------------------------------------------------


def user(content: str) -> dict:
    return {"role": "user", "content": content}


async def answer_from_policies(model: ModelClient, retriever: Retriever, k: int, state: State) -> dict:
    """Search the policies and take facts from them, each with a quote that code has checked."""
    queries = [state["message"][:500], *state["triage"]["search_queries"][:2]]
    found = await asyncio.to_thread(retriever.search, queries, k)
    _event(
        "retrieval",
        queries=found.queries,
        latency_ms=found.latency_ms,
        hits=[{"id": h.chunk.id, "heading": h.chunk.heading, "dense_rank": h.dense_rank, "bm25_rank": h.bm25_rank} for h in found.hits],
    )
    passages = [{"id": h.chunk.id, "heading": h.chunk.heading, "text": h.chunk.text} for h in found.hits]
    blocks = [data_block(p["id"], f"{p['heading']}\n{p['text']}") for p in passages]
    done = await model.complete(
        "knowledge",
        instructions=prompts.KNOWLEDGE,
        input=[user("\n".join([*blocks, customer_block(state), conversation_block(state)]))],
        schema=PolicyAnswer,
    )
    answer, dropped = _verified(done.parsed, passages)
    _event("policy_answer", answerable=answer["answerable"], facts=answer["facts"], missing=answer["missing"], unverified_quotes=dropped)
    return {"passages": passages, "policy_answer": answer}


async def file_case(tools: Toolbox, me: Principal, reason: str, summary: str, recommended: str, refund: policy.Refund | None) -> dict:
    """Put the ticket in the right specialist queue and return the case."""
    queue, priority = policy.ROUTES[reason]
    summary = summary if len(summary) >= 40 else f"{summary} (No further summary was written; see the conversation.)"
    facts = {"proposed_refund": asdict(refund)} if refund else None
    filed = await tools.call(
        "escalate_ticket",
        {"queue": queue, "priority": priority, "reason_code": reason.upper(), "summary": summary, "recommended_action": recommended, "facts": facts},
        me,
    )
    return {
        "reason": reason,
        "queue": queue,
        "priority": priority,
        "summary": summary,
        "recommended_action": recommended,
        "refund": asdict(refund) if refund else None,
        "due_at": filed.data["sla_due_at"] if filed.ok else None,
        "response_time": "within 1 hour during specialist hours" if priority == "urgent" else "within 1 business day",
        "filed": filed.ok,
    }


def holding_reply(case: dict) -> str:
    """Used when no model-written reply can be trusted. Always true, never promises an outcome."""
    return f"Thanks for writing. I have passed your message to a support specialist, who will look at it and reply {case['response_time']}. You don't need to send it again."


def _outcome(state: State) -> str:
    if state.get("escalation") or state.get("open_case"):
        return "escalated"
    report = state.get("report") or {}
    if any(r["tool"] in WRITES and r["ok"] for r in state["tool_results"]):
        return "action_taken"
    if report.get("question"):
        return "asked_customer"
    if state.get("policy_answer") and not state["policy_answer"]["answerable"] and not state["tool_results"]:
        return "abstained"
    return "answered"


def _verified(answer: PolicyAnswer, passages: list[dict]) -> tuple[dict, int]:
    """Keep only facts whose quote really is in the passage they name. No verified fact means no answer."""
    texts = {p["id"]: _plain(p["text"]) for p in passages}

    def is_quoted(quote: str, text: str) -> bool:
        """Every sentence or list item of the quote is in the passage. Skipping one in between is fine, inventing one is not."""
        parts = [p for p in (_plain(part) for part in re.split(r"(?<=[.:;])\s+|\n", quote)) if p]
        return len(" ".join(parts)) >= 8 and all(p in text for p in parts)

    kept = [f for f in answer.facts if is_quoted(f.quote, texts.get(f.passage_id, ""))]
    result = {**answer.model_dump(), "facts": [f.model_dump() for f in kept], "answerable": answer.answerable and bool(kept)}
    if answer.answerable and not kept:
        result["missing"] = "No passage supports an answer."
    return result, len(answer.facts) - len(kept)


def _slim(outcome: ToolOutcome) -> dict:
    return {k: v for k, v in asdict(outcome).items() if k not in {"duration_ms", "attempts", "key"}}


def _refused(tool: str, args: dict, verdict: Verdict) -> dict:
    error = {
        "code": verdict.check.upper(),
        "message": verdict.detail,
        "next_step": "Do not try again. If the customer wants this, ask them to say so.",
        "requires_specialist": False,
        "retryable": False,
    }
    return {"call_id": "", "tool": tool, "args": args, "ok": False, "data": None, "error": error, "replayed": False}


_SINGLE_TOOLS = [
    {
        "type": "function",
        "name": "search_policies",
        "description": "Search the store's policy library. Give one to three short English queries in the words a policy would use.",
        "strict": True,
        "parameters": {
            "type": "object",
            "properties": {"queries": {"type": "array", "items": {"type": "string"}}},
            "required": ["queries"],
            "additionalProperties": False,
        },
    },
    {
        "type": "function",
        "name": "escalate",
        "description": "Hand the case to a human specialist. Look up the order first, so the summary is complete.",
        "strict": True,
        "parameters": {
            "type": "object",
            "properties": {
                "reason": {"type": "string", "enum": sorted(set(policy.ROUTES) - {"system_failure"})},
                "summary": {"type": "string", "description": "Three to five sentences: what they want, what was found, what decision is needed."},
            },
            "required": ["reason", "summary"],
            "additionalProperties": False,
        },
    },
]
