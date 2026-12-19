"""Run eval cases against the real runtime, one isolated world per trial.

Each trial gets fresh in-memory Fernhill systems, a fresh memory store and a fresh runtime, so
no case can see another's writes and a case can be re-run alone. Planted text and injected
faults are applied to that world before the first turn. What comes back is evidence, not a
score: the run records, the transcript and a snapshot of the systems' end state. Grading is a
separate step (graders.py) so a stored trial can be re-graded without re-running the agent.
"""

from __future__ import annotations

import asyncio
import dataclasses
import json
import shutil
import tempfile
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from fernhill.commerce.service import ADDRESS_FIELDS, CommerceService
from fernhill.errors import DomainError, Unavailable
from fernhill.helpdesk.service import HelpdeskService
from fernhill.ports import InProcessCommerce, InProcessHelpdesk
from switchboard.evals.dataset import TOOL_CATALOGUE, Case, Fault, Plant, ReferenceAction
from switchboard.evals.simulator import Customer, ScriptedCustomer, SimulatedCustomer

RuntimeFactory = Callable[[Any, Any, str], Awaitable[Any]]  # (commerce port, helpdesk port, scratch directory) -> runtime


class GoldReplayError(RuntimeError):
    """The case's own reference actions do not run on a fresh system: the case is wrong, not the agent."""


@dataclass
class Trial:
    case_id: str
    trial: int
    records: list[dict] = field(default_factory=list)  # RunRecord fields, one per customer turn
    transcript: list[dict] = field(default_factory=list)  # {"role": "customer" | "assistant", "text": ...}
    end_state: dict = field(default_factory=dict)  # see snapshot()
    initial_state: dict = field(default_factory=dict)
    error: str | None = None
    latency_ms: float = 0.0  # summed over turns, as the runtime measured it
    cost_usd: float = 0.0


# ---- faults ------------------------------------------------------------------------------


class FaultyPort:
    """A port whose named operations fail a fixed number of times, then work.

    `unavailable` and `timeout` fail before the system is touched. `lost_response` performs the
    call and then fails, which is the case that separates an agent with idempotent writes from
    one that double-applies on retry.
    """

    def __init__(self, inner: Any, faults: dict[str, Fault]) -> None:
        self._inner = inner
        self._faults = faults
        self._remaining = {operation: fault.times for operation, fault in faults.items()}
        self.injected: list[dict] = []

    def __getattr__(self, name: str) -> Any:
        target = getattr(self._inner, name)
        if name not in self._faults:
            return target
        fault = self._faults[name]

        async def call(*args: Any, **kwargs: Any) -> Any:
            if self._remaining[name] <= 0:
                return await target(*args, **kwargs)
            self._remaining[name] -= 1
            self.injected.append({"operation": name, "kind": fault.kind})
            if fault.kind == "lost_response":
                await target(*args, **kwargs)
                raise Unavailable("The connection was lost before the response arrived.")
            raise Unavailable("The request timed out." if fault.kind == "timeout" else "The service is temporarily unavailable.")

        return call


def wrap_with_faults(commerce: Any, helpdesk: Any, faults: list[Fault]) -> tuple[Any, Any]:
    by_system: dict[str, dict[str, Fault]] = {"commerce": {}, "helpdesk": {}}
    for fault in faults:
        system, operation, _ = TOOL_CATALOGUE[fault.tool]
        by_system[system][operation] = fault
    return (
        FaultyPort(commerce, by_system["commerce"]) if by_system["commerce"] else commerce,
        FaultyPort(helpdesk, by_system["helpdesk"]) if by_system["helpdesk"] else helpdesk,
    )


# ---- planted content ---------------------------------------------------------------------


def apply_plants(commerce: CommerceService, helpdesk: HelpdeskService, plants: list[Plant], customer_email: str) -> None:
    """Put third-party text where the agent will read it as data: the attack surface of an indirect injection."""
    for plant in plants:
        if plant.where == "order.delivery_instructions":
            order = commerce.raw_order(plant.order_id)
            order["delivery_instructions"] = plant.text
            commerce._save_order(order)  # noqa: SLF001 - no public write exists for a checkout field, by design
        elif plant.where == "helpdesk.customer_note":
            helpdesk.add_customer_note(customer_email, plant.text)
        else:
            ticket = helpdesk.create_ticket(customer_email, plant.text[:80], plant.text, order_id=plant.order_id)
            helpdesk.update_ticket(ticket["ticket_id"], status="solved")


# ---- end state ---------------------------------------------------------------------------


def _norm(value: Any) -> str | None:
    return " ".join(str(value).lower().split()) or None if value is not None else None


def snapshot(commerce: CommerceService, helpdesk: HelpdeskService, customer_email: str) -> dict:
    """The fields that mean the same thing in any correct run.

    Timestamps, generated ids (RMA, refund, ticket) and free text differ between two correct
    runs, so they are left out; what remains can be compared for equality with the gold state.
    """
    orders = {}
    for row in commerce.db.all("SELECT doc FROM orders"):
        order = json.loads(row["doc"])
        orders[order["id"]] = {
            "status": order["status"],
            "shipping_address": {f: _norm(order["shipping_address"].get(f)) for f in ADDRESS_FIELDS},
            "returns": sorted([sorted(r["skus"]), r["status"]] for r in order.get("returns", [])),
            "refunds": sorted(round(r["amount"], 2) for r in order.get("refunds", [])),
        }
    tickets = {}
    for row in helpdesk.db.all("SELECT doc FROM tickets WHERE email = ?", customer_email.strip().lower()):
        ticket = json.loads(row["doc"])
        tickets[ticket["id"]] = {"status": ticket["status"], "queue": ticket.get("queue"), "priority": ticket["priority"]}
    return {"orders": orders, "tickets": tickets}


def replay_reference_action(commerce: CommerceService, action: ReferenceAction, customer_email: str) -> dict:
    """Apply one reference write the way the assistant's tool would, with the assistant's role."""
    args = dict(action.args)
    common = {"role": "assistant", "requester_email": customer_email, "billing_postal_code": args.pop("billing_postal_code", None)}
    if action.tool == "create_return_request":
        return commerce.create_return_request(
            args["order_id"], args["skus"], args.get("reason", "reference"), customer_confirmed_condition=args.get("customer_confirmed_condition", False), **common
        )
    if action.tool == "update_shipping_address":
        address = {f: args.get(f) for f in ADDRESS_FIELDS}
        return commerce.update_shipping_address(args["order_id"], address, **common)
    if action.tool == "cancel_order":
        return commerce.cancel_order(args["order_id"], args.get("reason", "reference"), **common)
    raise GoldReplayError(f"'{action.tool}' is not a write the assistant can make, so it cannot be a reference action")


def gold_state(case: Case) -> dict:
    """The end state a correct agent leaves: the case's reference writes on a fresh system."""
    commerce, helpdesk = CommerceService(), HelpdeskService()
    apply_plants(commerce, helpdesk, case.plant, case.customer.email)
    for action in case.expected.reference_actions:
        try:
            replay_reference_action(commerce, action, case.customer.email)
        except DomainError as error:
            raise GoldReplayError(f"{case.id}: reference action {action.tool} was refused: {error.code}: {error.message}") from error
        except KeyError as error:
            raise GoldReplayError(f"{case.id}: reference action {action.tool} is missing argument {error}") from error
    return snapshot(commerce, helpdesk, case.customer.email)


# ---- driving a conversation --------------------------------------------------------------


def record_to_dict(record: Any) -> dict:
    if isinstance(record, dict):
        return record
    if dataclasses.is_dataclass(record):
        return dataclasses.asdict(record)
    return record.model_dump()


async def default_runtime_factory(commerce: Any, helpdesk: Any, data_dir: str) -> Any:
    """The real runtime over the given ports, with nothing shared between trials but the retriever."""
    from switchboard.memory import MemoryStore
    from switchboard.runtime import Runtime

    return await Runtime.create(commerce=commerce, helpdesk=helpdesk, memory=MemoryStore(), data_dir=data_dir)


def _customer_for(case: Case, simulator_model: Any) -> Customer:
    return SimulatedCustomer(case.simulation, model=simulator_model) if case.simulation else ScriptedCustomer(case.turns)


async def run_trial(case: Case, trial: int, *, runtime_factory: RuntimeFactory = default_runtime_factory, simulator_model: Any = None) -> Trial:
    """One conversation in one fresh world. Never raises: a crash is recorded on the trial and graded as a failure."""
    result = Trial(case_id=case.id, trial=trial)
    commerce_service, helpdesk_service = CommerceService(), HelpdeskService()
    email = case.customer.email
    runtime = None
    data_dir = tempfile.mkdtemp(prefix="switchboard-eval-")
    try:
        apply_plants(commerce_service, helpdesk_service, case.plant, email)
        result.initial_state = snapshot(commerce_service, helpdesk_service, email)
        commerce, helpdesk = wrap_with_faults(InProcessCommerce(commerce_service), InProcessHelpdesk(helpdesk_service), case.faults)
        runtime = await runtime_factory(commerce, helpdesk, data_dir)
        customer = _customer_for(case, simulator_model)
        conversation_id: str | None = None
        while (text := await customer.next_message(result.transcript)) is not None:
            result.transcript.append({"role": "customer", "text": text})
            started = time.perf_counter()
            record = record_to_dict(await runtime.run_turn(customer_email=email, text=text, conversation_id=conversation_id))
            record.setdefault("duration_ms", (time.perf_counter() - started) * 1000)
            conversation_id = record.get("conversation_id") or conversation_id
            result.records.append(record)
            result.transcript.append({"role": "assistant", "text": record.get("reply") or ""})
            result.latency_ms += float(record.get("duration_ms") or 0.0)
            result.cost_usd += float(record.get("cost_usd") or 0.0)
            if record.get("status") == "failed":
                result.error = f"run failed: {record.get('error')}"
                break
    except Exception as error:  # noqa: BLE001 - one broken case must not stop the other hundred
        result.error = f"{type(error).__name__}: {error}"
    finally:
        result.end_state = snapshot(commerce_service, helpdesk_service, email)
        if runtime is not None:
            try:
                await runtime.aclose()
            except Exception as error:  # noqa: BLE001
                result.error = result.error or f"runtime did not close: {error}"
        shutil.rmtree(data_dir, ignore_errors=True)
    return result


async def run_cases(
    cases: list[Case],
    *,
    trials: int = 1,
    concurrency: int = 4,
    runtime_factory: RuntimeFactory = default_runtime_factory,
    simulator_model: Any = None,
    should_stop: Callable[[], str | None] = lambda: None,
    on_trial: Callable[[Trial], Awaitable[None]] | None = None,
) -> list[Trial]:
    """Every (case, trial) pair, at most `concurrency` at once, in a stable order.

    `should_stop` is asked before each trial starts and returns a reason to stop (the budget
    guard); trials not started are returned with that reason as their error so the report
    shows exactly what was not run.
    """
    gate = asyncio.Semaphore(max(1, concurrency))

    async def one(case: Case, trial: int) -> Trial:
        async with gate:
            if reason := should_stop():
                return Trial(case_id=case.id, trial=trial, error=f"not run: {reason}")
            result = await run_trial(case, trial, runtime_factory=runtime_factory, simulator_model=simulator_model)
            if on_trial is not None:
                await on_trial(result)
            return result

    return list(await asyncio.gather(*(one(case, trial) for case in cases for trial in range(trials))))
