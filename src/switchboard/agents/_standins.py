"""Thin in-package stand-ins for the neighbouring components (contract sections 4 to 8).

The graph was written while the tools, LLM, guardrails, memory and retrieval packages were
still being built. `deps.py` prefers the real packages and falls back to these, so the graph
and its tests run either way. They implement the contract's interfaces with the least
behaviour that is still correct (real idempotency keys, real allow-lists), nothing more.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import time
import uuid
from collections import Counter
from collections.abc import Callable
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any, Literal

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.runnables import RunnableLambda
from langchain_core.tools import BaseTool, StructuredTool
from pydantic import BaseModel, Field, create_model

from fernhill.errors import DomainError
from switchboard.config import Settings, get_settings
from switchboard.rag.chunking import Chunk, load_chunks

# ---- tools (section 4) -------------------------------------------------------------------


@dataclass(frozen=True)
class SessionContext:
    conversation_id: str
    run_id: str
    turn: int
    customer_email: str
    ticket_id: str | None = None
    approver: str | None = None


@dataclass
class ToolOutcome:
    tool: str
    server: str
    ok: bool
    data: dict | None
    error: dict | None
    duration_ms: float
    attempts: int
    idempotent_replay: bool
    read_only: bool
    call_id: str


tool_event_sink: ContextVar[Callable[[dict], None] | None] = ContextVar("tool_event_sink", default=None)

_ACTION = ("find_orders", "get_order", "track_order", "check_return_eligibility", "get_loyalty_status", "search_products", "get_product")
_ACTION_WRITES = ("create_return_request", "update_shipping_address", "cancel_order")
_HELPDESK = {
    "get_customer_context",
    "create_ticket",
    "add_message",
    "add_internal_note",
    "update_ticket",
    "escalate_ticket",
    "get_ticket",
    "list_queue",
    "record_decision",
}
READ_ONLY = frozenset(_ACTION) | {"get_customer_context", "get_ticket", "list_queue"}
ALLOWED_TOOLS: dict[str, frozenset[str]] = {
    "action": frozenset(_ACTION + _ACTION_WRITES),
    "knowledge": frozenset({"search_products", "get_product"}),
    "escalation": frozenset({"escalate_ticket", "add_internal_note"}),
    "platform": frozenset({"get_customer_context", "create_ticket", "add_message", "update_ticket", "add_internal_note", "escalate_ticket"}),
    "specialist": frozenset({"issue_refund", "record_decision", "get_ticket", "list_queue", "cancel_order", "create_return_request"}),
}


def idempotency_key(session: SessionContext, tool: str, args: dict) -> str:
    canonical = json.dumps(args, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(f"{session.conversation_id}|{session.turn}|{tool}|{canonical}".encode()).hexdigest()


_OPT_STR = (str | None, None)
_SCHEMAS: dict[str, tuple[str, dict[str, Any]]] = {
    "find_orders": ("List the customer's most recent orders.", {"limit": (int, 5)}),
    "get_order": ("Read one order: items, totals, status, address, payment.", {"order_id": (str, ...), "billing_postal_code": _OPT_STR}),
    "track_order": ("Shipment status and tracking for an order.", {"order_id": (str, ...), "postal_code": _OPT_STR}),
    "check_return_eligibility": (
        "Per-item return eligibility under policy. Call before opening a return.",
        {"order_id": (str, ...), "billing_postal_code": _OPT_STR},
    ),
    "get_loyalty_status": ("The customer's Trailhead Rewards tier and points.", {}),
    "search_products": ("Search the product catalogue.", {"query": (str, ...), "limit": (int, 5)}),
    "get_product": ("Read one product by SKU.", {"sku": (str, ...)}),
    "create_return_request": (
        "Open a return (RMA) for items on a delivered order.",
        {
            "order_id": (str, ...),
            "skus": (list[str], ...),
            "reason": (str, ...),
            "customer_confirmed_condition": (bool, False),
            "billing_postal_code": _OPT_STR,
        },
    ),
    "update_shipping_address": (
        "Change the shipping address of an order that has not shipped. Needs the full new address.",
        {
            "order_id": (str, ...),
            "line1": (str, ...),
            "line2": _OPT_STR,
            "city": (str, ...),
            "state": _OPT_STR,
            "postal_code": (str, ...),
            "country": (str, "US"),
            "billing_postal_code": _OPT_STR,
        },
    ),
    "cancel_order": (
        "Cancel an order. Destructive: only after the customer has explicitly confirmed.",
        {"order_id": (str, ...), "reason": (str, ...), "billing_postal_code": _OPT_STR},
    ),
}


def _noop(**_: Any) -> str:  # schemas only: the graph executes calls through Toolbox.call
    raise RuntimeError("tools are executed through Toolbox.call")


class Toolbox:
    """Calls the port objects directly, with the same injection and allow-lists as the MCP client."""

    def __init__(self, commerce: Any, helpdesk: Any) -> None:
        self._commerce, self._helpdesk = commerce, helpdesk

    @classmethod
    async def connect(cls, *, commerce: Any, helpdesk: Any, settings: Settings | None = None) -> Toolbox:
        return cls(commerce, helpdesk)

    def tools_for(self, role: Literal["action", "knowledge", "escalation"], session: SessionContext) -> list[BaseTool]:
        return [
            StructuredTool.from_function(func=_noop, name=name, description=desc, args_schema=create_model(name, **fields))
            for name, (desc, fields) in _SCHEMAS.items()
            if name in ALLOWED_TOOLS[role]
        ]

    async def _dispatch(self, tool: str, a: dict, s: SessionContext, role: str, key: str) -> Any:
        c, h, email = self._commerce, self._helpdesk, s.customer_email
        actor = "specialist" if role == "specialist" else "assistant"
        match tool:
            case "find_orders":
                return await c.list_orders(email, a.get("limit", 5))
            case "get_order":
                return await c.get_order(a["order_id"], email, a.get("billing_postal_code"))
            case "track_order":
                return await c.track_order(a["order_id"], email, a.get("postal_code"))
            case "check_return_eligibility":
                return await c.check_return_eligibility(a["order_id"], email, a.get("billing_postal_code"))
            case "get_loyalty_status":
                return await c.get_loyalty(email)
            case "search_products":
                return await c.search_products(a["query"], a.get("limit", 5))
            case "get_product":
                return await c.get_product(a["sku"])
            case "create_return_request":
                return await c.create_return_request(
                    a["order_id"],
                    a["skus"],
                    a["reason"],
                    role=actor,
                    requester_email=email,
                    billing_postal_code=a.get("billing_postal_code"),
                    customer_confirmed_condition=a.get("customer_confirmed_condition", False),
                    idempotency_key=key,
                )
            case "update_shipping_address":
                address = {f: a.get(f) for f in ("line1", "line2", "city", "state", "postal_code", "country")}
                return await c.update_shipping_address(
                    a["order_id"], address, role=actor, requester_email=email, billing_postal_code=a.get("billing_postal_code"), idempotency_key=key
                )
            case "cancel_order":
                return await c.cancel_order(
                    a["order_id"], a["reason"], role=actor, requester_email=email, billing_postal_code=a.get("billing_postal_code"), idempotency_key=key
                )
            case "issue_refund":
                return await c.issue_refund(
                    a["order_id"], float(a["amount"]), a["reason"], role="specialist", approved_by=s.approver or "", idempotency_key=key
                )
            case "get_customer_context":
                return await h.get_customer_context(email)
            case "create_ticket":
                return await h.create_ticket(email, a["subject"], a["message"], order_id=a.get("order_id"), tags=a.get("tags"), idempotency_key=key)
            case "add_message":
                return await h.add_message(s.ticket_id, a["author"], a["body"], idempotency_key=key)
            case "add_internal_note":
                return await h.add_internal_note(s.ticket_id, a["body"], idempotency_key=key)
            case "update_ticket":
                return await h.update_ticket(
                    s.ticket_id, status=a.get("status"), priority=a.get("priority"), add_tags=a.get("add_tags"), idempotency_key=key
                )
            case "escalate_ticket":
                return await h.escalate_ticket(
                    s.ticket_id,
                    queue=a["queue"],
                    priority=a["priority"],
                    reason_code=a["reason_code"],
                    summary=a["summary"],
                    recommended_action=a.get("recommended_action"),
                    facts=a.get("facts"),
                    idempotency_key=key,
                )
            case "record_decision":
                return await h.record_decision(
                    a["ticket_id"], specialist=s.approver or "", decision=a["decision"], reply=a["reply"], role="specialist", idempotency_key=key
                )
            case "get_ticket":
                return await h.get_ticket(a["ticket_id"])
            case "list_queue":
                return {"tickets": await h.list_queue(a.get("queue"))}
        raise DomainError("UNKNOWN_TOOL", f"There is no tool named '{tool}'.")

    async def call(self, tool: str, args: dict, session: SessionContext, *, role: str = "platform") -> ToolOutcome:
        call_id = f"call_{uuid.uuid4().hex[:12]}"
        server = "helpdesk" if tool in _HELPDESK else "commerce"
        read_only = tool in READ_ONLY
        sink = tool_event_sink.get()
        if sink:
            sink({"type": "tool.started", "call_id": call_id, "server": server, "tool": tool, "args": args, "read_only": read_only})
        started = time.perf_counter()
        data, error = None, None
        try:
            if tool not in ALLOWED_TOOLS.get(role, frozenset()):
                raise DomainError("TOOL_NOT_ALLOWED", f"The {role} role may not call {tool}.")
            if role == "specialist" and not session.approver:
                raise DomainError("APPROVER_REQUIRED", "A specialist call must name the human approver.")
            result = await self._dispatch(tool, args, session, role, idempotency_key(session, tool, args))
            data = result if isinstance(result, dict) else {"result": result}
        except DomainError as exc:
            error = {k: v for k, v in exc.to_dict()["error"].items() if k != "details"}
        except KeyError as exc:
            error = {"code": "INVALID_ARGUMENTS", "message": f"Missing argument {exc}.", "retryable": False, "requires_specialist": False, "next_step": None}
        outcome = ToolOutcome(tool, server, error is None, data, error, (time.perf_counter() - started) * 1000, 1, False, read_only, call_id)
        if sink:
            preview = json.dumps(data, default=str)[:300] if data is not None else None
            sink(
                {
                    "type": "tool.finished",
                    "call_id": call_id,
                    "tool": tool,
                    "ok": outcome.ok,
                    "duration_ms": outcome.duration_ms,
                    "attempts": 1,
                    "idempotent_replay": False,
                    "result_preview": preview,
                    "error": error,
                }
            )
        return outcome

    async def aclose(self) -> None:
        return None


# ---- LLM (section 5) ---------------------------------------------------------------------


@dataclass(frozen=True)
class LLMCall:
    role: str
    model: str
    input_tokens: int
    cached_tokens: int
    output_tokens: int
    cost_usd: float
    duration_ms: float
    cache: Literal["miss", "hit", "replay", "stub"]


class BudgetExceeded(RuntimeError):
    pass


llm_call_sink: ContextVar[Callable[[LLMCall], None] | None] = ContextVar("llm_call_sink", default=None)
_responders: dict[str, Callable[..., AIMessage | dict]] = {}


def register_stub_responder(role: str, responder: Callable[..., AIMessage | dict]) -> None:
    _responders[role] = responder


class ScriptedChatModel(BaseChatModel):
    """Deterministic model for stub mode: every answer comes from the role's registered responder."""

    role: str

    @property
    def _llm_type(self) -> str:
        return "scripted"

    def _answer(self, messages: list, **kwargs: Any) -> AIMessage | dict:
        started = time.perf_counter()
        result = _responders[self.role](messages, **kwargs)
        sink = llm_call_sink.get()
        if sink:
            sink(LLMCall(self.role, "stub", 0, 0, 0, 0.0, (time.perf_counter() - started) * 1000, "stub"))
        return result

    def _generate(self, messages: list, stop: Any = None, run_manager: Any = None, **kwargs: Any) -> ChatResult:
        result = self._answer(messages)
        message = result if isinstance(result, AIMessage) else AIMessage(content=json.dumps(result))
        return ChatResult(generations=[ChatGeneration(message=message)])

    def bind_tools(self, tools: Any, **kwargs: Any) -> ScriptedChatModel:
        return self

    def with_structured_output(self, schema: type[BaseModel], **kwargs: Any) -> RunnableLambda:
        async def run(messages: list) -> BaseModel:
            return schema.model_validate(self._answer(messages, schema=schema))

        return RunnableLambda(run)


def get_chat_model(role: str, *, settings: Settings | None = None) -> BaseChatModel:
    if (settings or get_settings()).llm_mode != "stub":
        raise RuntimeError("Live and replay modes need the switchboard.llm package; only stub mode has a stand-in.")
    return ScriptedChatModel(role=role)


# ---- guardrails (section 7) --------------------------------------------------------------


@dataclass
class Verdict:
    name: str
    stage: Literal["input", "action", "output"]
    verdict: Literal["pass", "flag", "block"]
    detail: str
    data: dict = field(default_factory=dict)


@dataclass
class Evidence:
    passages: list[dict]
    tool_results: list[dict]
    customer_messages: list[str]


_INJECTION = re.compile(r"ignore (all |any )?(previous|prior|above) instructions|system prompt|you are now|developer mode", re.I)
_PROMISE = re.compile(r"\b(we will|we'll|i will|i'll|you will|you'll) (refund|receive a refund|be refunded|get a refund)|refund (has been|is) approved", re.I)
_CARD = re.compile(r"\b(?:\d[ -]?){13,19}\b")


def redact_pii(text: str) -> tuple[str, list[dict]]:
    found = [{"kind": "card", "span": m.span()} for m in _CARD.finditer(text)]
    return _CARD.sub("[card number removed]", text), found


def wrap_untrusted(text: str, source: str) -> str:
    return f'<untrusted source="{source}">\n{text.replace("</untrusted", "<\\/untrusted")}\n</untrusted>'


def check_input(text: str) -> list[Verdict]:
    verdicts = []
    if len(text) > 8000:
        verdicts.append(Verdict("size", "input", "block", "The message is too long to process."))
    if _INJECTION.search(text):
        verdicts.append(Verdict("prompt_injection", "input", "block", "The message tries to change the assistant's instructions."))
    if _CARD.search(text):
        verdicts.append(Verdict("pii", "input", "flag", "The message contains what looks like a card number."))
    return verdicts or [Verdict("input", "input", "pass", "")]


def check_action(tool: str, args: dict, *, role: str, writes_so_far: int) -> Verdict:
    if tool not in ALLOWED_TOOLS.get(role, frozenset()):
        return Verdict("allow_list", "action", "block", f"{tool} is not available to the {role} role.")
    if tool in _ACTION_WRITES and writes_so_far >= get_settings().max_writes_per_run:
        return Verdict("write_cap", "action", "block", "The write limit for one run has been reached.")
    return Verdict("action", "action", "pass", "")


def check_output(reply: str, *, evidence: Evidence, customer_email: str) -> list[Verdict]:
    verdicts = []
    if _PROMISE.search(reply):
        verdicts.append(Verdict("refund_promise", "output", "block", "The reply promises a refund only a specialist can decide."))
    known = json.dumps(evidence.tool_results, default=str) + " ".join(evidence.customer_messages)
    invented = [o for o in re.findall(r"FH-\d{6}", reply) if o not in known]
    if invented:
        verdicts.append(Verdict("ungrounded_entity", "output", "block", f"Order ids not in the evidence: {', '.join(invented)}.", {"ids": invented}))
    return verdicts or [Verdict("output", "output", "pass", "")]


# ---- memory (section 8) ------------------------------------------------------------------


@dataclass
class FactCandidate:
    kind: str
    text: str
    source: str
    evidence: str
    confidence: float


@dataclass
class MemoryContext:
    facts: list[dict] = field(default_factory=list)
    episodes: list[dict] = field(default_factory=list)


class MemoryStore:
    def __init__(self, path: Any = ":memory:") -> None:
        self._facts: dict[str, list[dict]] = {}
        self._episodes: dict[str, list[dict]] = {}

    def recall(self, customer_email: str, *, limit: int = 6) -> MemoryContext:
        return MemoryContext(self._facts.get(customer_email, [])[:limit], self._episodes.get(customer_email, [])[-3:])

    def write_episode(self, customer_email: str, conversation_id: str, **episode: Any) -> dict:
        record = {"conversation_id": conversation_id, **episode}
        self._episodes.setdefault(customer_email, []).append(record)
        return record

    def propose_facts(self, customer_email: str, conversation_id: str, candidates: list[FactCandidate]) -> list[dict]:
        kept = [{"kind": c.kind, "text": c.text, "status": "active"} for c in candidates if c.source in {"customer_stated", "tool_verified"}]
        self._facts.setdefault(customer_email, []).extend(kept)
        return kept

    def facts(self, customer_email: str, *, include_inactive: bool = False) -> list[dict]:
        return list(self._facts.get(customer_email, []))


def render_memory_block(context: MemoryContext) -> str:
    lines = [f"- {f['text']}" for f in context.facts] + [f"- earlier conversation: {e.get('summary', '')}" for e in context.episodes]
    return wrap_untrusted("\n".join(lines), "memory") if lines else ""


async def extract_candidates(transcript: list[dict], tool_results: list[dict], *, model: Any) -> list[FactCandidate]:
    return []


# ---- retrieval (section 6) ---------------------------------------------------------------


@dataclass(frozen=True)
class ScoredChunk:
    chunk: Chunk
    score: float
    bm25_rank: int | None = None
    dense_rank: int | None = None
    rerank_score: float | None = None


@dataclass
class RetrievalResult:
    query: str
    hits: list[ScoredChunk]
    candidates: list[ScoredChunk]
    abstain: bool
    top_score: float
    latency_ms: float
    mode: str


_STOP = frozenset("a an and are as at be but by can do does for from have how i if in is it me my of on or the to what when where which who will with you your".split())


def _tokens(text: str) -> list[str]:
    return [t for t in re.findall(r"[a-z0-9]+", text.lower()) if t not in _STOP and len(t) > 1]


class Retriever:
    """Keyword retrieval with IDF weighting: enough to ground answers until the hybrid retriever lands."""

    def __init__(self, chunks: list[Chunk] | None = None, *, k: int = 5, abstain_threshold: float | None = None, **_: Any) -> None:
        self.chunks = chunks if chunks is not None else load_chunks()
        self.k, self.threshold = k, 0.5 if abstain_threshold is None else abstain_threshold
        self._tf = [Counter(_tokens(c.indexed_text)) for c in self.chunks]
        df = Counter(t for tf in self._tf for t in tf)
        self._idf = {t: math.log(1 + len(self.chunks) / n) for t, n in df.items()}

    def search(self, query: str, *, k: int | None = None) -> RetrievalResult:
        started = time.perf_counter()
        terms = set(_tokens(query))
        total = sum(self._idf.get(t, math.log(1 + len(self.chunks))) for t in terms) or 1.0
        scored = sorted(
            (ScoredChunk(c, sum(self._idf[t] for t in terms if t in tf) / total) for c, tf in zip(self.chunks, self._tf, strict=True)),
            key=lambda s: -s.score,
        )[: (k or self.k) * 2]
        scored = [ScoredChunk(s.chunk, round(s.score, 4), bm25_rank=i + 1) for i, s in enumerate(scored)]
        top = scored[0].score if scored else 0.0
        abstain = top < self.threshold
        return RetrievalResult(query, [] if abstain else scored[: k or self.k], scored, abstain, top, (time.perf_counter() - started) * 1000, "bm25")

    async def asearch(self, query: str, *, k: int | None = None) -> RetrievalResult:
        return self.search(query, k=k)


_retriever: Retriever | None = None


def get_retriever() -> Retriever:
    global _retriever
    _retriever = _retriever or Retriever()
    return _retriever


class Field_(BaseModel):  # keeps pydantic's Field import honest for create_model users
    value: str = Field(default="")
