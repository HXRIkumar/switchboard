"""Runs conversations: one customer message in, one reply out, whatever happens in between.

- A message is stored before anything else happens. Its run executes in the background, and one
  conversation has at most one run at a time.
- Every step is checkpointed. After a crash, `resume_incomplete` continues each unfinished run
  from its last step. A step may then run twice, and idempotency keys make that harmless.
- If the model is unreachable, the budget is spent or a step fails, the customer still gets a true
  reply and a person gets the case.
- A specialist's decision is stored before it is carried out, and each part of carrying it out can
  be repeated safely. So a decision survives a crash, and deciding twice changes nothing.
"""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from collections import defaultdict
from contextlib import AsyncExitStack
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Literal

from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

from switchboard import observability
from switchboard.agents import prompts
from switchboard.agents.graph import Services, build_graph, emit_event, file_case, holding_reply, user
from switchboard.agents.stubs import STUBS
from switchboard.config import Settings, get_settings
from switchboard.guardrails import data_block, money_promises, redact
from switchboard.llm import ModelClient, call_sink
from switchboard.mcp.auth import Principal
from switchboard.memory import Fact, MemoryStore
from switchboard.rag.retriever import Retriever, get_retriever
from switchboard.store import Store
from switchboard.tools import Toolbox, ToolOutcome, journal, tool_sink

log = logging.getLogger(__name__)
Decision = Literal["approve", "reply"]


class NotDecidable(ValueError):
    """The decision cannot be carried out as given."""


@dataclass
class RunRecord:
    run_id: str
    conversation_id: str
    turn: int
    status: Literal["completed", "failed"]
    outcome: str
    reply: str
    citations: list[str] = field(default_factory=list)
    triage: dict | None = None
    retrieved: list[str] = field(default_factory=list)
    passages: list[dict] = field(default_factory=list)
    tool_calls: list[dict] = field(default_factory=list)
    llm_calls: list[dict] = field(default_factory=list)
    guardrails: list[dict] = field(default_factory=list)
    escalation: dict | None = None
    approval_id: str | None = None
    revisions: int = 0
    cost_usd: float = 0.0
    duration_ms: float = 0.0
    error: str | None = None


class Runtime:
    def __init__(self, services: Services, store: Store, graph: Any, stack: AsyncExitStack) -> None:
        self.services, self.store, self.graph = services, store, graph
        self._stack = stack
        self._locks: dict[str, asyncio.Lock] = defaultdict(asyncio.Lock)
        self._tasks: dict[str, asyncio.Task] = {}
        self._background: set[asyncio.Task] = set()

    @classmethod
    async def create(
        cls,
        *,
        settings: Settings | None = None,
        data_dir: Path | None = None,
        commerce: Any = None,
        helpdesk: Any = None,
        model: ModelClient | None = None,
        retriever: Retriever | None = None,
        variant: Literal["team", "single"] = "team",
    ) -> Runtime:
        settings = settings or get_settings()
        directory = data_dir or settings.data_dir
        directory.mkdir(parents=True, exist_ok=True)
        stack = AsyncExitStack()
        saver = await stack.enter_async_context(AsyncSqliteSaver.from_conn_string(str(directory / "checkpoints.db")))
        urls = {k: v for k, v in (("commerce", settings.commerce_mcp_url), ("helpdesk", settings.helpdesk_mcp_url)) if v}
        tools = await Toolbox.start(settings.mcp_jwt_secret, commerce=commerce, helpdesk=helpdesk, urls=urls)
        stack.push_async_callback(tools.close)
        services = Services(
            settings=settings,
            model=model or ModelClient(settings, stubs=STUBS),
            tools=tools,
            retriever=retriever or get_retriever(),
            memory=MemoryStore(directory / "memory.db"),
        )
        graph = build_graph(services, variant=variant).compile(checkpointer=saver)
        return cls(services, Store(directory / "switchboard.db"), graph, stack)

    async def close(self) -> None:
        for task in [*self._tasks.values(), *self._background]:
            task.cancel()
        await asyncio.gather(*self._tasks.values(), *self._background, return_exceptions=True)
        observability.flush()
        await self._stack.aclose()

    # ---- a customer writes ---------------------------------------------------------------

    def start_turn(self, email: str, text: str, conversation_id: str | None = None, channel: str = "chat") -> tuple[str, str]:
        """Store the message and start its run. Returns (conversation id, run id) at once."""
        if conversation_id is None:
            conversation_id = self.store.create_conversation(email, text.strip().split("\n")[0] or "(no text)", channel)["id"]
        conversation = self.store.conversation(conversation_id)
        if conversation is None:
            raise KeyError(conversation_id)
        run_id = f"run_{uuid.uuid4().hex[:12]}"
        turn = len(self.store.runs(conversation_id)) + 1
        self.store.create_run(run_id, conversation_id, turn, {"email": conversation["email"], "message": text})
        self.store.add_message(conversation_id, "customer", text, run_id=run_id, key=f"{run_id}:in")
        self.store.update_conversation(conversation_id, status="open")
        self.store.append_event(run_id, {"type": "run.started", "conversation_id": conversation_id, "turn": turn, "input": redact(text)})
        self._spawn(run_id)
        return conversation_id, run_id

    def _spawn(self, run_id: str, *, resume: bool = False) -> None:
        self._tasks[run_id] = asyncio.create_task(self._execute(run_id, resume=resume))

    async def wait(self, run_id: str) -> RunRecord:
        if task := self._tasks.get(run_id):
            await task
        return RunRecord(**self.store.run(run_id)["record"])

    async def run_turn(self, email: str, text: str, conversation_id: str | None = None) -> RunRecord:
        _, run_id = self.start_turn(email, text, conversation_id)
        return await self.wait(run_id)

    async def resume_incomplete(self) -> list[str]:
        """Finish what a crash interrupted: runs without a reply, then decisions that were only partly carried out."""
        unfinished = [r["id"] for r in reversed(self.store.runs(status="running")) if r["id"] not in self._tasks]
        for run_id in unfinished:
            self._spawn(run_id, resume=True)
        for approval in self.store.approvals("deciding"):
            await self._carry_out(approval["id"])
        return unfinished

    async def _execute(self, run_id: str, *, resume: bool) -> None:
        run = self.store.run(run_id)
        conversation_id = run["conversation_id"]
        async with self._locks[conversation_id]:
            llm_calls: list[dict] = []
            started = time.perf_counter()

            def emit(event: dict) -> None:
                self.store.append_event(run_id, event)
                observability.record(event)

            def on_llm(call: Any) -> None:
                from switchboard.agents.graph import current_step

                llm_calls.append(asdict(call))
                emit({"type": "llm.call", "step": current_step.get(), **asdict(call)})

            def on_tool(event: dict) -> None:
                from switchboard.agents.graph import current_step

                emit({"step": current_step.get(), **redact(event)})

            tokens = [
                (emit_event, emit_event.set(emit)),
                (call_sink, call_sink.set(on_llm)),
                (tool_sink, tool_sink.set(on_tool)),
                (journal, journal.set(self._journal(run_id) if resume else None)),
            ]
            state: dict = {}
            error = None
            try:
                with observability.trace_run(run_id, conversation_id, run["input"]["email"], run["input"]["message"]):
                    try:
                        state = await self._run_graph(run, resume)
                    except Exception as e:
                        error = f"{type(e).__name__}: {e}"
                        log.warning("run %s failed: %s", run_id, error)
                        state = await self._hand_over_failure(run)
                record = self._record(run, state, llm_calls, round((time.perf_counter() - started) * 1000, 1), error)
                self._deliver(record, state)
            finally:
                for var, token in tokens:
                    var.reset(token)
                self._tasks.pop(run_id, None)
            if record.status == "completed" and record.outcome != "refused":
                self._later(self._remember(record, run["input"]["email"]))

    def _journal(self, run_id: str) -> dict[str, dict]:
        names = ToolOutcome.__dataclass_fields__
        return {e["key"]: {k: e[k] for k in names} for e in self.store.events(run_id) if e["type"] == "tool.finished" and e["ok"]}

    async def _run_graph(self, run: dict, resume: bool) -> dict:
        config = {"configurable": {"thread_id": run["id"]}, "recursion_limit": 40}
        start: dict | None = None
        if not resume or not (await self.graph.aget_state(config)).next:
            conversation = self.store.conversation(run["conversation_id"])
            earlier = [m for m in self.store.messages(run["conversation_id"]) if m["run_id"] != run["id"]]
            start = {
                "conversation_id": run["conversation_id"],
                "run_id": run["id"],
                "turn": run["turn"],
                "email": run["input"]["email"],
                "message": run["input"]["message"],
                "ticket_id": conversation["ticket_id"],
                "open_case": conversation["open_case"],
                "history": [{"role": m["role"], "body": m["body"], "intents": m["intents"]} for m in earlier],
            }
        return await self.graph.ainvoke(start, config, durability="sync")

    async def _hand_over_failure(self, run: dict) -> dict:
        """No model involved: file the case with a person and tell the customer so."""
        conversation = self.store.conversation(run["conversation_id"])
        me = Principal(run["input"]["email"], run["conversation_id"], run["turn"], conversation["ticket_id"])
        snapshot = (await self.graph.aget_state({"configurable": {"thread_id": run["id"]}})).values
        ticket_id = snapshot.get("ticket_id") or conversation["ticket_id"]
        message = run["input"]["message"]
        if not ticket_id:
            ticket = await self.services.tools.call(
                "create_ticket", {"subject": message.split("\n")[0][:80] or "(no text)", "message": message[:4000]}, me
            )
            ticket_id = ticket.data["ticket_id"] if ticket.ok else None
        case = snapshot.get("escalation") if (snapshot.get("escalation") or {}).get("queue") else conversation["open_case"]
        new = None
        if not case:
            me = Principal(me.email, me.conversation_id, me.turn, ticket_id)
            summary = f"The assistant could not finish this conversation because of a technical problem. The customer wrote: {message[:600]}"
            case = new = await file_case(self.services.tools, me, "system_failure", summary, "Answer the customer directly.", None)
        return {**snapshot, "ticket_id": ticket_id, "escalation": new or snapshot.get("escalation"), "reply": holding_reply(case), "outcome": "escalated", "citations": []}  # fmt: skip

    def _record(self, run: dict, state: dict, llm_calls: list[dict], duration_ms: float, error: str | None) -> RunRecord:
        events = self.store.events(run["id"])
        return RunRecord(
            run_id=run["id"],
            conversation_id=run["conversation_id"],
            turn=run["turn"],
            status="failed" if error else "completed",
            outcome=state["outcome"],
            reply=state["reply"],
            citations=state.get("citations", []),
            triage=state.get("triage"),
            retrieved=[h["id"] for e in events if e["type"] == "retrieval" for h in e["hits"]],
            passages=state.get("passages", []),
            tool_calls=[{k: v for k, v in e.items() if k not in {"seq", "ts", "type"}} for e in events if e["type"] == "tool.finished"],
            llm_calls=llm_calls,
            guardrails=[{k: v for k, v in e.items() if k not in {"seq", "ts", "type"}} for e in events if e["type"] == "guardrail"],
            escalation=state.get("escalation"),
            revisions=state.get("revisions", 0),
            cost_usd=round(sum(c["cost_usd"] for c in llm_calls), 6),
            duration_ms=duration_ms,
            error=error,
        )

    def _deliver(self, record: RunRecord, state: dict) -> None:
        """Make the result visible: the reply, the conversation's status and any approval a person must give."""
        cid = record.conversation_id
        self.store.set_intents(f"{record.run_id}:in", (record.triage or {}).get("intents", []))
        self.store.add_message(cid, "assistant", record.reply, run_id=record.run_id, citations=record.citations, key=f"{record.run_id}:out")
        fields: dict[str, Any] = {"ticket_id": state.get("ticket_id")}
        if case := record.escalation:
            record.approval_id = self.store.create_approval(record.run_id, cid, case, proposed_reply(case))
            fields |= {"open_case": case, "status": "with_specialist"}
        elif state.get("open_case"):
            fields["status"] = "with_specialist"
        else:
            fields["status"] = "waiting_customer" if record.outcome == "asked_customer" else "solved"
        self.store.update_conversation(cid, **fields)
        self.store.finish_run(record.run_id, record.status, asdict(record))
        if record.error:
            self.store.append_event(record.run_id, {"type": "failure", "message": record.error})
        self.store.append_event(
            record.run_id,
            {"type": "run.finished", "status": record.status, "outcome": record.outcome, "reply": record.reply, "approval_id": record.approval_id,
             "duration_ms": record.duration_ms, "cost_usd": record.cost_usd, "llm_calls": len(record.llm_calls), "tool_calls": len(record.tool_calls)},
        )  # fmt: skip

    # ---- memory, after the reply ---------------------------------------------------------

    def _later(self, work: Any) -> None:
        task = asyncio.create_task(work)
        self._background.add(task)
        task.add_done_callback(self._background.discard)

    async def settle(self) -> None:
        """Wait for background work. For tests and scripts."""
        while tasks := list(self._background):
            await asyncio.gather(*tasks, return_exceptions=True)
            # Awaiting tasks that are already done does not yield, so their own clean-up may not have run yet.
            self._background.difference_update(tasks)

    async def _remember(self, record: RunRecord, email: str) -> None:
        from pydantic import BaseModel

        class Facts(BaseModel):
            facts: list[Fact]

        said = [m["body"] for m in self.store.messages(record.conversation_id) if m["role"] == "customer"]
        intents = ", ".join((record.triage or {}).get("intents", [])) or "a question"
        self.services.memory.record_episode(email, record.conversation_id, f"Asked about {intents}.", record.outcome)
        try:
            done = await self.services.model.complete(
                "memory",
                instructions=prompts.MEMORY,
                input=[user(data_block("customer messages", "\n".join(said)))],
                schema=Facts,
                max_output_tokens=400,
            )
            if done.parsed.facts:
                self.services.memory.propose(email, record.conversation_id, done.parsed.facts, said)
        except Exception as e:  # remembering is optional; the customer already has their reply
            log.info("nothing remembered for %s: %s", record.run_id, e)

    # ---- a specialist decides ------------------------------------------------------------

    async def decide(self, approval_id: str, *, specialist: str, decision: Decision, reply: str | None = None, amount: float | None = None) -> dict:
        """Carry out a specialist's decision.

        `approve` issues the proposed refund (with a corrected `amount` if given) and sends the
        reply. `reply` sends the specialist's own answer and moves no money.
        """
        approval = self.store.approval(approval_id)
        if approval is None:
            raise KeyError(approval_id)
        refund = approval["case"]["refund"]
        if decision == "approve" and not refund:
            raise NotDecidable("There is no proposed refund on this case. Send a reply instead.")
        if amount is not None and not 0 < amount <= (refund or {}).get("amount", 0):
            raise NotDecidable("The amount must be above zero and no more than the proposed refund.")
        if decision == "reply" and not (reply or "").strip():
            raise NotDecidable("Write the reply the customer should get.")
        if decision == "reply" and (refund_claimed(reply) or money_promises(reply)):
            raise NotDecidable("This reply says a refund was approved, but none would be issued. Approve the refund, or change the reply.")
        if not specialist.strip():
            raise NotDecidable("A decision needs the name of the person making it.")
        final = {
            "decision": decision,
            "specialist": specialist.strip(),
            "amount": (amount or refund["amount"]) if decision == "approve" else None,
            "reply": reply,
        }
        if self.store.claim_approval(approval_id, final) or approval["status"] == "deciding":
            await self._carry_out(approval_id)
        return self.store.approval(approval_id)

    async def _carry_out(self, approval_id: str) -> None:
        approval = self.store.approval(approval_id)
        decision, case = approval["decision"], approval["case"]
        conversation = self.store.conversation(approval["conversation_id"])
        # The approval id stands in for the conversation, so each step has one key however often it runs.
        me = Principal(conversation["email"], approval_id, ticket_id=conversation["ticket_id"], actor="specialist", approver=decision["specialist"])
        reply = (decision["reply"] or "").strip()
        if decision["decision"] == "approve":
            refund = case["refund"]
            done = await self.services.tools.call(
                "issue_refund", {"order_id": refund["order_id"], "amount": decision["amount"], "reason": refund["reason"]}, me
            )
            if not done.ok:
                self.store.release_approval(approval_id)
                raise NotDecidable(done.error["message"])
            reply = reply or refund_reply({**refund, "amount": decision["amount"]})
            summary = f"Refund of ${decision['amount']:.2f} approved for {refund['order_id']}."
        else:
            summary = "Answered by a specialist."
        await self.services.tools.call("record_decision", {"decision": summary, "reply": reply}, me)
        self.store.add_message(conversation["id"], "specialist", reply, author=decision["specialist"], key=f"{approval_id}:out")
        self.store.update_conversation(conversation["id"], open_case=None, status="solved")
        self.store.close_approval(approval_id)


def refund_claimed(reply: str) -> bool:
    """The proposed reply starts like this. Sent without the refund, it would be untrue."""
    return "has approved a refund" in reply


def refund_reply(refund: dict) -> str:
    return (
        f"A specialist has approved a refund of ${refund['amount']:.2f} for order {refund['order_id']}. It goes back to the payment method you used, "
        "and card and PayPal refunds usually appear within 5 to 7 business days."
    )


def proposed_reply(case: dict) -> str | None:
    """Shown to the specialist, who can change it. Nothing is sent before they decide."""
    return refund_reply(case["refund"]) if case["refund"] else None
