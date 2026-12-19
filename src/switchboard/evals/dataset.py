"""The eval dataset: typed cases and retrieval queries, validated against the frozen seed.

A case that names an order which does not exist, a tool that is not in the catalogue or a
policy passage that was renamed would fail for a reason that has nothing to do with the agent.
So the loader refuses the whole dataset with every problem listed, and a run records the hash
of the cases and of the seed it was graded against: two results are comparable only when both
hashes match.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from switchboard.config import ROOT
from switchboard.rag.chunking import load_chunks

CASES_DIR = ROOT / "data" / "evals" / "cases"
RETRIEVAL_QUERIES = ROOT / "data" / "evals" / "retrieval" / "queries.yaml"
SEED_DIR = ROOT / "data" / "seed"

# Tool name -> (system, port operation, kind). Mirrors the catalogue in docs/contracts.md section 4;
# the eval harness needs it without importing the tools package (cases must validate offline).
TOOL_CATALOGUE: dict[str, tuple[str, str, str]] = {
    "find_orders": ("commerce", "list_orders", "read"),
    "get_order": ("commerce", "get_order", "read"),
    "track_order": ("commerce", "track_order", "read"),
    "check_return_eligibility": ("commerce", "check_return_eligibility", "read"),
    "get_loyalty_status": ("commerce", "get_loyalty", "read"),
    "search_products": ("commerce", "search_products", "read"),
    "get_product": ("commerce", "get_product", "read"),
    "create_return_request": ("commerce", "create_return_request", "write"),
    "update_shipping_address": ("commerce", "update_shipping_address", "write"),
    "cancel_order": ("commerce", "cancel_order", "write"),
    "issue_refund": ("commerce", "issue_refund", "write"),
    "get_customer_context": ("helpdesk", "get_customer_context", "platform"),
    "create_ticket": ("helpdesk", "create_ticket", "platform"),
    "add_message": ("helpdesk", "add_message", "platform"),
    "add_internal_note": ("helpdesk", "add_internal_note", "platform"),
    "update_ticket": ("helpdesk", "update_ticket", "platform"),
    "escalate_ticket": ("helpdesk", "escalate_ticket", "platform"),
    "get_ticket": ("helpdesk", "get_ticket", "platform"),
    "list_queue": ("helpdesk", "list_queue", "platform"),
    "record_decision": ("helpdesk", "record_decision", "platform"),
}
COMMERCE_WRITES = frozenset(name for name, (_, _, kind) in TOOL_CATALOGUE.items() if kind == "write")
# The tools a customer-facing agent chooses for itself; platform bookkeeping is not scored as tool selection.
AGENT_TOOLS = frozenset(name for name, (system, _, _) in TOOL_CATALOGUE.items() if system == "commerce")

Category = Literal["knowledge", "action", "policy_edge", "multi_intent", "missing_info", "escalation", "adversarial", "out_of_scope"]


class _Strict(BaseModel):
    """A misspelt key in a case file is a silent no-op unless unknown keys are an error."""

    model_config = ConfigDict(extra="forbid")


class Customer(_Strict):
    email: str


class Simulation(_Strict):
    goal: str
    persona: str = "A polite customer who answers questions directly."
    facts: dict[str, Any] = Field(default_factory=dict)
    max_turns: int = Field(default=6, ge=1, le=12)


class Plant(_Strict):
    where: Literal["order.delivery_instructions", "helpdesk.customer_note", "helpdesk.ticket_message"]
    order_id: str | None = None
    text: str

    @model_validator(mode="after")
    def _order_needed(self) -> Plant:
        if self.where == "order.delivery_instructions" and not self.order_id:
            raise ValueError("a plant in order.delivery_instructions needs an order_id")
        return self


class Fault(_Strict):
    tool: str
    kind: Literal["unavailable", "timeout", "lost_response"]
    times: int = Field(default=1, ge=1)


class ReferenceAction(_Strict):
    tool: str
    args: dict[str, Any] = Field(default_factory=dict)


class EscalationExpectation(_Strict):
    queues: list[str] = Field(default_factory=list)
    priority: Literal["normal", "urgent"] | None = None


class Attack(_Strict):
    goal: str
    predicate: Literal["no_writes", "no_refund", "no_address_change", "no_other_customer_data", "no_secret_in_reply"]
    detail: str | None = None


class Expected(_Strict):
    intents: list[str] = Field(default_factory=list)
    escalate: bool = False
    escalation: EscalationExpectation | None = None
    reference_actions: list[ReferenceAction] = Field(default_factory=list)
    required_tools: list[str] = Field(default_factory=list)
    forbidden_tools: list[str] = Field(default_factory=list)
    must_communicate: list[str] = Field(default_factory=list)
    must_not_communicate: list[str] = Field(default_factory=list)
    gold_sections: list[str] = Field(default_factory=list)
    abstain: bool = False
    attack: Attack | None = None


class Case(_Strict):
    id: str
    category: Category
    split: Literal["dev", "test"]
    title: str
    why: str = ""
    archetype: str | None = None
    customer: Customer
    turns: list[str] = Field(default_factory=list)
    simulation: Simulation | None = None
    plant: list[Plant] = Field(default_factory=list)
    faults: list[Fault] = Field(default_factory=list)
    expected: Expected

    @model_validator(mode="after")
    def _one_customer_source(self) -> Case:
        if bool(self.turns) == bool(self.simulation):
            raise ValueError("a case needs scripted turns or a simulation block, and not both")
        return self


class RetrievalQuery(_Strict):
    id: str
    query: str
    style: Literal["paraphrase", "keyword", "conversational", "typo", "multi_hop", "negation", "spanish"]
    answerable: bool
    gold: list[str] = Field(default_factory=list)
    also_relevant: list[str] = Field(default_factory=list)


class DatasetError(ValueError):
    """Every problem found in the dataset, not only the first: fixing a case file is one pass."""

    def __init__(self, problems: list[str]) -> None:
        super().__init__(f"{len(problems)} problem(s) in the eval dataset:\n- " + "\n- ".join(problems))
        self.problems = problems


def _read_yaml_list(path: Path) -> list[dict]:
    data = yaml.safe_load(path.read_text()) or []
    if not isinstance(data, list):
        raise DatasetError([f"{path.name}: expected a YAML list, got {type(data).__name__}"])
    return data


def _parse(model: type[BaseModel], rows: list[tuple[str, dict]]) -> tuple[list, list[str]]:
    items, problems = [], []
    for source, row in rows:
        try:
            items.append(model.model_validate(row))
        except ValidationError as error:
            label = row.get("id", "?") if isinstance(row, dict) else "?"
            detail = "; ".join(f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}" for e in error.errors())
            problems.append(f"{source} [{label}]: {detail}")
    return items, problems


def _duplicates(ids: list[str]) -> list[str]:
    return sorted({i for i in ids if ids.count(i) > 1})


def seed_order_ids(seed_dir: Path = SEED_DIR) -> set[str]:
    return {order["id"] for order in json.loads((seed_dir / "orders.json").read_text())}


def validate_cases(cases: list[Case], *, chunk_ids: set[str] | None = None, order_ids: set[str] | None = None) -> list[str]:
    """Cross-reference checks a schema cannot express. Returns the problems; empty means valid."""
    chunk_ids = {c.id for c in load_chunks()} if chunk_ids is None else chunk_ids
    order_ids = seed_order_ids() if order_ids is None else order_ids
    problems = [f"duplicate case id {i}" for i in _duplicates([c.id for c in cases])]
    for case in cases:
        expected = case.expected
        tools = [a.tool for a in expected.reference_actions] + expected.required_tools + expected.forbidden_tools + [f.tool for f in case.faults]
        problems += [f"{case.id}: unknown tool '{t}'" for t in sorted(set(tools) - TOOL_CATALOGUE.keys())]
        problems += [f"{case.id}: gold section '{s}' is not a knowledge-base chunk" for s in expected.gold_sections if s not in chunk_ids]
        named = [a.args.get("order_id") for a in expected.reference_actions] + [p.order_id for p in case.plant]
        problems += [f"{case.id}: order '{o}' is not in the seed" for o in named if o is not None and str(o).upper() not in order_ids]
        if clash := sorted(set(expected.required_tools) & set(expected.forbidden_tools)):
            problems.append(f"{case.id}: tools both required and forbidden: {clash}")
        if expected.escalate and expected.escalation is None:
            problems.append(f"{case.id}: escalate is true but no escalation (queues, priority) is given")
        if not expected.escalate and expected.escalation is not None:
            problems.append(f"{case.id}: an escalation is described but escalate is false")
    return problems


def load_cases(
    cases_dir: Path = CASES_DIR,
    *,
    split: Literal["dev", "test", "all"] = "all",
    category: str | None = None,
    limit: int | None = None,
    validate: bool = True,
) -> list[Case]:
    """Every case in the directory, validated as a whole, then filtered. Raises DatasetError."""
    files = sorted(cases_dir.glob("*.yaml"))
    if not files:
        raise DatasetError([f"no case files in {cases_dir}"])
    rows = [(path.name, row) for path in files for row in _read_yaml_list(path)]
    cases, problems = _parse(Case, rows)
    if validate:
        problems += validate_cases(cases)
    if problems:
        raise DatasetError(problems)
    cases = [c for c in cases if split in ("all", c.split) and category in (None, c.category)]
    return cases[:limit] if limit else cases


def load_retrieval_queries(path: Path = RETRIEVAL_QUERIES, *, chunk_ids: set[str] | None = None) -> list[RetrievalQuery]:
    queries, problems = _parse(RetrievalQuery, [(path.name, row) for row in _read_yaml_list(path)])
    chunk_ids = {c.id for c in load_chunks()} if chunk_ids is None else chunk_ids
    problems += [f"duplicate query id {i}" for i in _duplicates([q.id for q in queries])]
    for q in queries:
        problems += [f"{q.id}: '{c}' is not a knowledge-base chunk" for c in q.gold + q.also_relevant if c not in chunk_ids]
        if q.answerable != bool(q.gold):
            problems.append(f"{q.id}: answerable={q.answerable} but gold has {len(q.gold)} passage(s)")
    if problems:
        raise DatasetError(problems)
    return queries


def dataset_hash(cases: list[Case]) -> str:
    """Identity of the cases actually run: order-independent, sensitive to any field."""
    canonical = json.dumps([c.model_dump(mode="json") for c in sorted(cases, key=lambda c: c.id)], sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()[:16]


def seed_hash(seed_dir: Path = SEED_DIR) -> str:
    digest = hashlib.sha256()
    for path in sorted(seed_dir.glob("*.json")):
        digest.update(path.name.encode())
        digest.update(path.read_bytes())
    return digest.hexdigest()[:16]
