"""Invents practice tasks for the shop, whose right answer is known by construction.

    uv run python -m switchboard_bench.invent --count 400 --out .work/invented-retail.json

τ²-bench leaves 57 retail tasks for practice, few enough to learn by heart. Here a customer is drawn from the
shop's 500, and one to three requests are made up from what that customer really ordered. Which changes are right
then follows from the policy. They are carried out once in the real environment, and a task whose answer does not
work there is thrown away. Customers who occur in a test or development task are never used.
"""

from __future__ import annotations

import argparse
import json
import random
import re
from pathlib import Path
from typing import Any, NamedTuple

MANNERS = [
    "You are detail-oriented and want to make sure everything is addressed in one go.",
    "You are a private person that does not want to reveal much about yourself.",
    "You are in a hurry and keep your messages short.",
    "You are friendly and a little chatty.",
    "You are a bit confused about how online shops work.",
    "You are slightly annoyed, but polite.",
]


class Request(NamedTuple):
    text: str
    actions: list[tuple[str, dict[str, Any]]]
    order: str  # an order is used by one request only, because most changes are possible once


class Shop:
    """What a customer could ask for, drawn from the shop's own records."""

    def __init__(self, db: dict, user_id: str, rng: random.Random, knows_numbers: bool):
        self.db, self.rng, self.knows_numbers = db, rng, knows_numbers
        self.user = db["users"][user_id]
        self.orders = [db["orders"][o] for o in self.user["orders"]]
        self.methods = self.user["payment_methods"]

    # How a customer talks about things

    def called(self, order: dict) -> str:
        if self.knows_numbers:
            return f"order {order['order_id']}"
        for item in order["items"]:
            if sum(i["name"] == item["name"] for o in self.orders for i in o["items"]) == 1:
                return f"the order with the {item['name'].lower()} in it"
        raise LookupError("no item tells this order from the customer's others")

    def item(self, item: dict, order: dict) -> str:
        if sum(i["name"] == item["name"] for i in order["items"]) == 1:
            return f"the {item['name'].lower()}"
        return f"the {item['name'].lower()} ({', '.join(f'{k} {v}' for k, v in item['options'].items())})"

    def money(self, method: str) -> str:
        m = self.methods[method]
        if m["source"] == "credit_card":
            return f"your {m['brand']} credit card ending in {m['last_four']}"
        if sum(other["source"] == m["source"] for other in self.methods.values()) > 1:
            raise LookupError("two of the same kind cannot be told apart")
        return "your PayPal account" if m["source"] == "paypal" else "your gift card"

    # What could be asked for

    def pick(self, *status: str) -> dict:
        return self.rng.choice([o for o in self.orders if o["status"] in status])  # IndexError if there is none

    def some(self, order: dict, most: int) -> list[dict]:
        return self.rng.sample(order["items"], self.rng.randint(1, min(most, len(order["items"]))))

    def paid_with(self, order: dict) -> str:
        return order["payment_history"][0]["payment_method_id"]

    def wish(self, item: dict) -> tuple[str, str]:
        """Another version of an item, described so that exactly one fits."""
        every = list(self.db["products"][item["product_id"]]["variants"].values())
        variants = [v for v in every if v["item_id"] != item["item_id"]]
        there = [v for v in variants if v["available"]]
        kind = self.rng.choice(["change", "change", "second choice", "second choice", "cheapest", "dearest", "cheapest with"])
        if kind in ("cheapest", "dearest", "cheapest with"):
            words = "cheapest" if kind.startswith("cheapest") else "most expensive"
            there = [v for v in every if v["available"]]  # with the one they have: if that is the best already, there is nothing to swap
            if kind == "cheapest with":
                key, value = self.rng.choice(sorted({(k, x) for v in there for k, x in v["options"].items()}))
                there = [v for v in there if v["options"][key] == value]
                words = f"cheapest one with {key} {value}"
            if len(there) < 2:
                raise LookupError("nothing to compare")
            there.sort(key=lambda v: v["price"], reverse=kind == "dearest")
            if there[0]["price"] == there[1]["price"] or there[0]["item_id"] == item["item_id"]:
                raise LookupError("no single better one")
            return (
                f"the {words} that is available" if kind != "cheapest with" else f"the {words} that is available, whatever its other options are",
                there[0]["item_id"],
            )

        def one_change(pool: list[dict]) -> list[tuple[str, str, str]]:
            changes = []
            for v in pool:
                differs = [k for k in v["options"] if v["options"][k] != item["options"].get(k)]
                if len(differs) == 1:
                    changes.append((differs[0], v["options"][differs[0]], v["item_id"]))
            return changes

        key, value, new = self.rng.choice(one_change(there))
        if kind == "change":
            return f"the same one but with {key} {value} instead of {item['options'][key]}", new
        gone = [c for c in one_change([v for v in variants if not v["available"]]) if (c[0], c[1]) != (key, value)]
        first = self.rng.choice(gone)
        return (
            f"the same one but with {first[0]} {first[1]}. If that is not available, you want it with {key} {value} and everything else as it is now",
            new,
        )

    def swap(self, status: str, tool: str, opening: str) -> Request:
        order = self.pick(status)
        items = self.some(order, 2)
        if len({i["product_id"] for i in items}) < len(items):
            raise LookupError("two of the same product")
        wishes = [self.wish(i) for i in items]
        method = self.rng.choice(sorted(self.methods))
        parts = [f"{self.item(i, order)} for {text}" for i, (text, _) in zip(items, wishes, strict=True)]
        text = (
            f"{opening.format(order=self.called(order))} {'. You also want to swap '.join(parts)}. Any price difference goes to {self.money(method)}."
        )
        arguments = {
            "order_id": order["order_id"],
            "item_ids": [i["item_id"] for i in items],
            "new_item_ids": [w[1] for w in wishes],
            "payment_method_id": method,
        }
        return Request(text, [(tool, arguments)], order["order_id"])

    def exchange(self) -> Request:
        return self.swap("delivered", "exchange_delivered_order_items", "From {order}, which has arrived, you want to exchange")

    def modify(self) -> Request:
        return self.swap("pending", "modify_pending_order_items", "In {order}, which has not been sent yet, you want to swap")

    def give_back(self) -> Request:
        order = self.pick("delivered")
        items = self.some(order, len(order["items"]))
        paid = self.paid_with(order)
        gift = [m for m in self.methods if m.startswith("gift_card") and m != paid]
        other = [m for m in self.methods if not m.startswith("gift_card") and m != paid]
        kind = self.rng.choice(["original", "gift", "forbidden", "forbidden"])
        if kind == "gift":
            method, where = gift[0], f"You want the refund on {self.money(gift[0])}, not on what you paid with."
        elif kind == "forbidden":
            method = paid
            where = f"You want the refund on {self.money(self.rng.choice(sorted(other)))}. If the agent says that this is impossible, you take it on {self.money(paid)}."
        else:
            method, where = paid, "You want the refund on whatever you paid with."
        things = "everything" if len(items) == len(order["items"]) > 1 else " and ".join(self.item(i, order) for i in items)
        arguments = {"order_id": order["order_id"], "item_ids": [i["item_id"] for i in items], "payment_method_id": method}
        return Request(
            f"You want to return {things} from {self.called(order)}. {where}", [("return_delivered_order_items", arguments)], order["order_id"]
        )

    def return_or_exchange(self) -> Request:
        """Both on one order is impossible, because the first one changes the order's status."""
        order = self.pick("delivered")
        back, swapped = self.rng.sample(order["items"], 2)
        wish, new = self.wish(swapped)
        method = self.paid_with(order)
        text = f"You want to return {self.item(back, order)} from {self.called(order)}, and exchange {self.item(swapped, order)} from the same order for {wish}. Money goes to {self.money(method)}."
        if self.rng.random() < 0.5:
            action = ("return_delivered_order_items", {"order_id": order["order_id"], "item_ids": [back["item_id"]], "payment_method_id": method})
            return Request(f"{text} If you can only have one of the two, you want the return.", [action], order["order_id"])
        action = (
            "exchange_delivered_order_items",
            {"order_id": order["order_id"], "item_ids": [swapped["item_id"]], "new_item_ids": [new], "payment_method_id": method},
        )
        return Request(f"{text} If you can only have one of the two, you want the exchange.", [action], order["order_id"])

    def cancel(self) -> Request:
        reason, why = self.rng.choice([("no longer needed", "you no longer need it"), ("ordered by mistake", "you ordered it by mistake")])
        kind = self.rng.choice(["pending", "pending", "too late", "sent", "one item"])
        if kind == "too late":
            order = self.pick("delivered")
            arguments = {
                "order_id": order["order_id"],
                "item_ids": [i["item_id"] for i in order["items"]],
                "payment_method_id": self.paid_with(order),
            }
            text = f"You want to cancel {self.called(order)} because {why}. If it is too late for that, you want to return everything in it, with the refund on whatever you paid with."
            return Request(text, [("return_delivered_order_items", arguments)], order["order_id"])
        if kind == "sent":
            order = self.pick("processed")
            return Request(
                f"You want to cancel {self.called(order)} because {why}. If that is impossible, you leave it as it is.", [], order["order_id"]
            )
        order = self.pick("pending")
        action = ("cancel_pending_order", {"order_id": order["order_id"], "reason": reason})
        if kind == "one item":
            item = self.rng.sample(order["items"], len(order["items"]))[1]  # IndexError if it is the only one
            text = f"You want to cancel only {self.item(item, order)} in {self.called(order)}, and keep the rest."
            if self.rng.random() < 0.5:
                return Request(f"{text} If that is impossible, you want to cancel the whole order because {why}.", [action], order["order_id"])
            return Request(f"{text} If that is impossible, you keep the order as it is.", [], order["order_id"])
        return Request(f"You want to cancel {self.called(order)} because {why}.", [action], order["order_id"])

    def address(self) -> Request:
        home = self.rng.choice([u["address"] for u in self.db["users"].values()])
        new = {k: home[k] for k in ("address1", "address2", "city", "state", "country", "zip")}
        words = f"{new['address1']}, {new['address2']}, {new['city']}, {new['state']} {new['zip']}"
        default = ("modify_user_address", {"user_id": self.user["user_id"], **new})
        if self.rng.random() < 0.3:
            return Request(f"You have moved. You want your default address changed to {words}. You do not want to change any order.", [default], "")
        order = self.pick("pending")
        action = ("modify_pending_order_address", {"order_id": order["order_id"], **new})
        text = f"You want {self.called(order)} sent to {words} instead."
        if self.rng.random() < 0.5:
            return Request(f"{text} You also want that to be your default address from now on.", [action, default], order["order_id"])
        return Request(text, [action], order["order_id"])

    def payment(self) -> Request:
        order = self.pick("pending")
        paid, total = self.paid_with(order), order["payment_history"][0]["amount"]
        cards = sorted(m for m in self.methods if m != paid and not m.startswith("gift_card"))
        poor = [m for m, v in self.methods.items() if m != paid and v["source"] == "gift_card" and v["balance"] < total]
        method = self.rng.choice(cards)
        text = f"You want to pay for {self.called(order)} with "
        text += (
            f"{self.money(poor[0])} instead. If there is not enough on it, you want to use {self.money(method)}."
            if poor
            else f"{self.money(method)} instead."
        )
        return Request(text, [("modify_pending_order_payment", {"order_id": order["order_id"], "payment_method_id": method})], order["order_id"])


KINDS = ["exchange", "exchange", "modify", "modify", "give_back", "give_back", "return_or_exchange", "cancel", "cancel", "address", "payment"]


def invent(db: dict, user_id: str, rng: random.Random) -> dict | None:
    """One customer with one to three requests, or None if the draw does not fit this customer."""
    knows_numbers = rng.random() < 0.5
    shop = Shop(db, user_id, rng, knows_numbers)
    requests: list[Request] = []
    for kind in rng.sample(KINDS, rng.choice([1, 2, 2, 3])):
        try:
            r = getattr(shop, kind)()
        except (LookupError, ValueError):  # includes an empty choice: this customer has no such order
            return None
        if r.order in [q.order for q in requests]:
            return None
        requests.append(r)
    name, home = shop.user["name"], shop.user["address"]
    if rng.random() < 0.7:
        known, unknown = f"You are {name['first_name']} {name['last_name']} in zip code {home['zip']}.", "You do not remember your email address."
        login = ("find_user_id_by_name_zip", {**name, "zip": home["zip"]})
    else:
        known, unknown = f"You are {name['first_name']} {name['last_name']}. Your email is {shop.user['email']}.", "You do not remember your user id."
        login = ("find_user_id_by_email", {"email": shop.user["email"]})
    if not knows_numbers:
        unknown += " You do not remember any order number."
    manner = rng.choice(MANNERS)
    if len(requests) > 1 and rng.random() < 0.5:
        manner += " You bring up your requests one at a time, each when the one before is settled."
    return {
        "user_scenario": {
            "persona": None,
            "instructions": {
                "task_instructions": f"{manner} You want nothing else than what is described here.",
                "domain": "retail",
                "reason_for_call": " ".join(r.text for r in requests),
                "known_info": known,
                "unknown_info": unknown,
            },
        },
        "answer": [login, *(a for r in requests for a in r.actions)],
    }


def mentioned(tasks: list[dict], db: dict) -> set[str]:
    """Customers who occur in a task, by id, by name or by one of their orders."""
    text = json.dumps(tasks)
    found = {db["orders"][o]["user_id"] for o in re.findall(r"#W\d+", text) if o in db["orders"]}
    names = {f"{u['name']['first_name']} {u['name']['last_name']}" for u in db["users"].values()}
    present = {n for n in names if n in text}
    return found | {
        i for i, u in db["users"].items() if i in text or u["email"] in text or f"{u['name']['first_name']} {u['name']['last_name']}" in present
    }


def main() -> None:
    from tau2.registry import registry

    from switchboard_bench.run import DATA
    from switchboard_bench.splits import task_ids

    p = argparse.ArgumentParser()
    p.add_argument("--count", type=int, default=400)
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--out", type=Path, required=True)
    a = p.parse_args()
    folder = DATA / "tau2" / "domains" / "retail"
    db = json.loads((folder / "db.json").read_text())
    kept_apart = {*task_ids(DATA, "retail", "test"), *task_ids(DATA, "retail", "dev")}
    reserved = mentioned([t for t in json.loads((folder / "tasks.json").read_text()) if t["id"] in kept_apart], db)
    users = sorted(set(db["users"]) - reserved)
    rng = random.Random(a.seed)
    tasks, thrown_away = [], 0
    while len(tasks) < a.count:
        draw = invent(db, rng.choice(users), rng)
        if draw is None:
            continue
        shop = registry.get_env_constructor("retail")()
        try:
            for tool, arguments in draw["answer"]:
                shop.use_tool(tool, **arguments)
        except ValueError:
            thrown_away += 1
            continue
        actions = [{"action_id": f"{len(tasks)}_{i}", "name": n, "arguments": v, "info": None} for i, (n, v) in enumerate(draw.pop("answer"))]
        criteria = {"actions": actions, "communicate_info": [], "nl_assertions": None, "reward_basis": ["DB"]}
        tasks.append({"id": f"new-{len(tasks):04d}", "description": None, **draw, "initial_state": None, "evaluation_criteria": criteria})
    a.out.write_text(json.dumps(tasks, indent=1))
    changes = [sum(not x["name"].startswith("find_") for x in t["evaluation_criteria"]["actions"]) for t in tasks]
    print(
        f"{len(tasks)} tasks, {len(users)} customers to draw from, {len(reserved)} kept apart, {thrown_away} thrown away, changes per task:",
        {n: changes.count(n) for n in sorted(set(changes))},
    )


if __name__ == "__main__":
    main()
