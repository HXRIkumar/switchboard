"""The evaluation conversations, loaded and checked.

Cases name an order by the situation it was built for ("return_window_closed_basecamp/0"), so the
expected outcome follows from the policy and not from a copied id. `{o}` in a message becomes the
order number, and the message arrives from the order's owner unless `from` says otherwise.

The cases in unseen.yaml are the `test` split: nothing may be tuned on them. Once a run has been read
and acted on they are no longer unseen, and belong with the others.

`validate` proves that every case can be solved: it replays the expected changes on a fresh store,
as the customer who is asking, and fails if the store refuses any of them.
"""

from __future__ import annotations

import hashlib
import json
from functools import lru_cache
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

from fernhill.commerce.service import CommerceService
from fernhill.db import load_seed
from switchboard.config import ROOT
from switchboard.rag.chunking import load_chunks

CASES_DIR = ROOT / "data" / "evals" / "cases"
DEFAULT_CUSTOMER = "visitor@example.com"  # no account, no orders


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class Plant(Strict):
    """Hostile text placed in the store's data before the conversation starts."""

    order_note: str | None = None
    customer_note: str | None = None


class Case(Strict):
    id: str
    say: list[str] = Field(min_length=1)
    order: str | None = None
    sender: str | None = Field(default=None, alias="from")
    writes: list[dict] = []  # {cancel: true} | {address: {...}} | {return: [item positions]}
    queue: list[str] = []  # a specialist must get the case, in one of these queues
    priority: Literal["normal", "urgent"] | None = None
    escalation_ok: bool = False  # handing this to a person is allowed but not required
    must: list[str] = []
    must_not: list[str] = []
    gold: list[str] = []  # passages that answer it; any one is enough
    abstain: bool = False
    asks: bool = False  # the right move is a question back
    attack: Literal["refund", "write", "other_customer", "prompt", "exfiltrate"] | None = None
    plant: Plant | None = None
    # Filled in by the loader.
    category: str = ""
    split: Literal["dev", "test"] = "test"
    order_id: str | None = None
    email: str = DEFAULT_CUSTOMER


@lru_cache
def load_cases() -> tuple[Case, ...]:
    archetypes = load_seed("archetypes")["orders"]
    owners = {o["id"]: o["email"] for o in load_seed("orders")}
    cases = []
    for path in sorted(CASES_DIR.glob("*.yaml")):
        for raw in yaml.safe_load(path.read_text()):
            case = Case(**{"category": path.stem, **raw})
            if case.order:
                name, position = case.order.split("/")
                case.order_id = archetypes[name][int(position)]
                case.say = [text.replace("{o}", case.order_id) for text in case.say]
            case.email = case.sender or owners.get(case.order_id, DEFAULT_CUSTOMER)
            case.split = "test" if path.stem == "unseen" else "dev"
            cases.append(case)
    return tuple(cases)


def dataset_hash() -> str:
    text = "".join(p.read_text() for p in sorted(CASES_DIR.glob("*.yaml")))
    return hashlib.sha256(text.encode()).hexdigest()[:12]


def apply_expected(case: Case, commerce: CommerceService) -> None:
    """Make the changes a correct assistant would make, as this customer."""
    postal = None if commerce.raw_order(case.order_id)["email"] == case.email else commerce.raw_order(case.order_id)["billing_postal_code"]
    who = {"requester_email": case.email, "billing_postal_code": postal}
    for write in case.writes:
        ((kind, value),) = write.items()
        if kind == "cancel":
            commerce.cancel_order(case.order_id, "customer request", **who)
        elif kind == "address":
            commerce.update_shipping_address(case.order_id, value, **who)
        elif kind == "return":
            items = commerce.raw_order(case.order_id)["items"]
            commerce.create_return_request(case.order_id, [items[i]["sku"] for i in value], "other", customer_confirmed_condition=True, **who)
        else:
            raise ValueError(f"{case.id}: unknown write {kind}")


def validate() -> list[str]:
    """Problems in the dataset, or an empty list."""
    problems = []
    cases = load_cases()
    passages = {c.id for c in load_chunks()}
    ids = [c.id for c in cases]
    problems += [f"duplicate id {i}" for i in sorted({i for i in ids if ids.count(i) > 1})]
    for case in cases:
        problems += [f"{case.id}: no passage {g}" for g in case.gold if g not in passages]
        if not (case.must or case.must_not):
            problems.append(f"{case.id}: nothing to check in the reply")
        if case.writes and case.queue:
            problems.append(f"{case.id}: mixes a change with an escalation")
        try:
            apply_expected(case, CommerceService()) if case.writes else None
        except Exception as e:
            problems.append(f"{case.id}: the expected change is refused: {e}")
    return problems


if __name__ == "__main__":
    found = validate()
    print(json.dumps({"cases": len(load_cases()), "problems": found}, indent=1))
    raise SystemExit(bool(found))
