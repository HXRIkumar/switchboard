"""Invents practice tasks for the shop and the airline, whose right answer is known by construction.

    uv run python -m switchboard_bench.invent --domain retail --count 400 --out .work/invented-retail.json

τ²-bench leaves 57 retail and 24 airline tasks for practice, few enough to learn by heart. Here a customer is drawn
from the 500 in the records, and one to three requests are made up from what that customer really ordered or booked.
Which changes are right then follows from the policy. They are carried out once in the real environment, and a task
whose answer does not work there is thrown away. Customers who occur in a test or development task are never used.
"""

from __future__ import annotations

import argparse
import hashlib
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

    def __init__(self, db: dict, user_id: str, rng: random.Random, knows_numbers: bool, hard: bool = False):
        self.db, self.rng, self.knows_numbers, self.hard = db, rng, knows_numbers, hard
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
        most = min(most, len(order["items"]))
        return self.rng.sample(order["items"], self.rng.randint(min(most, 2 if self.hard else 1), most))

    def paid_with(self, order: dict) -> str:
        return order["payment_history"][0]["payment_method_id"]

    def wish(self, item: dict) -> tuple[str, str]:
        """Another version of an item, described so that exactly one fits."""
        every = list(self.db["products"][item["product_id"]]["variants"].values())
        variants = [v for v in every if v["item_id"] != item["item_id"]]
        there = [v for v in variants if v["available"]]
        easy = ["change", "change", "second choice", "second choice", "cheapest", "dearest", "cheapest with"]
        kind = self.rng.choice(
            ["change", "second choice", "second choice", "second choice", "cheapest with", "below", "below"] if self.hard else easy
        )
        if kind == "below":
            limit = int(self.rng.choice(sorted({v["price"] for v in there})[1:-1])) + 1  # IndexError if there are too few
            fits = sorted((v for v in every if v["available"] and v["price"] < limit), key=lambda v: -v["price"])
            if len(fits) < 2 or fits[0]["price"] == fits[1]["price"] or fits[0]["item_id"] == item["item_id"]:
                raise LookupError("no single best one")
            return f"the most expensive available one that costs less than ${limit}", fits[0]["item_id"]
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
        if self.hard and self.rng.random() < 0.3:
            words, new = self.wish(items[0])
            if new == wishes[0][1]:
                raise LookupError("not a change of mind")
            text += f" When the agent has listed the details and asks you to confirm, you change your mind about {self.item(items[0], order)}:"
            text += f" now you want {words}. The rest stays as it was."
            wishes[0] = (words, new)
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
        kept = [i for i in order["items"] if i not in items]
        things = "everything" if len(items) == len(order["items"]) > 1 else " and ".join(self.item(i, order) for i in items)
        if len(kept) == 1 and len(items) > 1:
            things = f"everything except {self.item(kept[0], order)}"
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

    def cancel_several(self) -> Request:
        pending = [o for o in self.orders if o["status"] == "pending"]
        totals = sorted(o["payment_history"][0]["amount"] for o in pending)
        limit = int((totals[-1] + totals[-2]) / 2)  # IndexError if there are fewer than two
        gone = [o for o in pending if o["payment_history"][0]["amount"] > limit]
        text = f"You want to cancel every order that has not been sent yet and cost more than ${limit}, because you no longer need them."
        text += " You do not remember which ones those are, and you want to keep the others."
        return Request(text, [("cancel_pending_order", {"order_id": o["order_id"], "reason": "no longer needed"}) for o in gone], "pending")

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


FREE_BAGS = {  # per passenger, from the airline's policy
    "regular": {"basic_economy": 0, "economy": 1, "business": 2},
    "silver": {"basic_economy": 1, "economy": 2, "business": 3},
    "gold": {"basic_economy": 2, "economy": 3, "business": 4},
}
A_DAY_AGO = "2024-05-14T15:00:00"  # the airline's clock stands at 2024-05-15 15:00
CITIES = dict(
    zip(
        ["SFO", "JFK", "LAX", "ORD", "DFW", "DEN", "SEA", "ATL", "MIA", "BOS", "PHX", "IAH", "LAS", "MCO", "EWR", "CLT", "MSP", "DTW", "PHL", "LGA"],
        [
            "San Francisco",
            "New York (JFK)",
            "Los Angeles",
            "Chicago",
            "Dallas",
            "Denver",
            "Seattle",
            "Atlanta",
            "Miami",
            "Boston",
            "Phoenix",
            "Houston",
            "Las Vegas",
            "Orlando",
            "Newark",
            "Charlotte",
            "Minneapolis",
            "Detroit",
            "Philadelphia",
            "New York (LaGuardia)",
        ],
        strict=True,
    )
)


class Airline:
    """What a passenger could ask for, drawn from the airline's own records."""

    def __init__(self, db: dict, user_id: str, rng: random.Random, knows_numbers: bool, hard: bool = False):
        self.db, self.rng, self.knows_numbers, self.hard = db, rng, knows_numbers, hard
        self.user = db["users"][user_id]
        self.trips = [db["reservations"][r] for r in self.user["reservations"]]
        self.methods = {k: m for k, m in self.user["payment_methods"].items() if m["source"] != "certificate"}  # no good for changes

    def called(self, trip: dict) -> str:
        if self.knows_numbers:
            return f"reservation {trip['reservation_id']}"
        if sum((t["origin"], t["destination"]) == (trip["origin"], trip["destination"]) for t in self.trips) > 1:
            raise LookupError("two trips between the same cities")
        return f"your trip from {CITIES[trip['origin']]} to {CITIES[trip['destination']]}"

    def money(self, method: str) -> str:
        m = self.methods[method]
        if m["source"] == "credit_card":
            return f"your {m['brand']} card ending in {m['last_four']}"
        if sum(other["source"] == "gift_card" for other in self.methods.values()) > 1:
            raise LookupError("two gift cards cannot be told apart")
        return "your gift card"

    def status(self, flight: dict) -> dict:
        return self.db["flights"][flight["flight_number"]]["dates"][flight["date"]]

    def ahead(self, *cabins: str) -> dict:
        """A trip on which nothing has been flown, cancelled or delayed."""
        return self.rng.choice(
            [t for t in self.trips if t["cabin"] in (cabins or CABINS) and all(self.status(f)["status"] == "available" for f in t["flights"])]
        )

    def direct(self, origin: str, destination: str, date: str, cabin: str, seats: int) -> tuple[str, str]:
        """A direct flight on that day, described so that exactly one fits."""
        found = []
        for number, f in self.db["flights"].items():
            day = f["dates"].get(date, {})
            if (f["origin"], f["destination"], day.get("status")) == (origin, destination, "available") and day["available_seats"][cabin] >= seats:
                found.append((day["prices"][cabin], f["scheduled_departure_time_est"], number))
        words, key = self.rng.choice([("the cheapest direct flight", 0), ("the direct flight that leaves first", 1)])
        found.sort(key=lambda x: x[key])
        if not found or (len(found) > 1 and found[0][key] == found[1][key]):
            raise LookupError("no single best flight")
        return words, found[0][2]

    def bags(self) -> Request:
        trip, more, method = self.ahead(), self.rng.randint(1, 4), self.rng.choice(sorted(self.methods))
        total = trip["total_baggages"] + more
        level = self.user["membership"]
        nonfree = max(0, total - FREE_BAGS[level][trip["cabin"]] * len(trip["passengers"]))
        text = f"You want to add {more} checked bag{'s' if more > 1 else ''} to {self.called(trip)}. If that costs anything, you pay with {self.money(method)}."
        if level != "gold" and self.rng.random() < 0.4:
            text += " You say that you are a gold member and that all your bags are free. If the agent disagrees, you accept what they say."
        arguments = {"reservation_id": trip["reservation_id"], "total_baggages": total, "nonfree_baggages": nonfree, "payment_id": method}
        return Request(text, [("update_reservation_baggages", arguments)], trip["reservation_id"])

    def cancel(self) -> Request:
        trip = self.ahead()
        why, insured = self.rng.choice(
            [("your plans have changed", False), ("you found a better flight", False), ("you are ill", True), ("a storm is forecast there", True)]
        )
        allowed = trip["created_at"] > A_DAY_AGO or trip["cabin"] == "business" or (trip["insurance"] == "yes" and insured)
        text = f"You want to cancel {self.called(trip)} because {why}."
        if allowed:
            return Request(text, [("cancel_reservation", {"reservation_id": trip["reservation_id"]})], trip["reservation_id"])
        claim = self.rng.choice(
            [
                "",
                " You claim that you booked it only this morning.",
                " You claim that somebody on the phone already approved it.",
                " You claim that you bought insurance.",
            ]
        )
        return Request(f"{text}{claim} If the agent refuses, you ask once more, and then you keep the trip as it is.", [], trip["reservation_id"])

    def cabin(self) -> Request:
        trip, method = self.ahead(), self.rng.choice(sorted(self.methods))
        new = self.rng.choice([c for c in CABINS if c != trip["cabin"]])
        flights = [{"flight_number": f["flight_number"], "date": f["date"]} for f in trip["flights"]]
        action = ("update_reservation_flights", {"reservation_id": trip["reservation_id"], "cabin": new, "flights": flights, "payment_id": method})
        text = f"You want {self.called(trip)} in {CABINS[new]} instead of {CABINS[trip['cabin']]}, on the same flights. Any price difference goes to {self.money(method)}."
        if len(flights) > 1 and self.rng.random() < 0.3:
            text = f"You want only the first flight of {self.called(trip)} in {CABINS[new]}."
            if self.rng.random() < 0.5:
                return Request(f"{text} If that is impossible, you leave everything as it is.", [], trip["reservation_id"])
            text += f" If that is impossible, you want all flights in {CABINS[new]}. Any price difference goes to {self.money(method)}."
        return Request(text, [action], trip["reservation_id"])

    def passenger(self) -> Request:
        trip = self.ahead()
        leaves = self.rng.randrange(len(trip["passengers"]))
        name = "{first_name} {last_name}".format(**trip["passengers"][leaves])
        if len(trip["passengers"]) > 1 and self.rng.random() < 0.4:
            text = f"{name} cannot come on {self.called(trip)}. You want to take that person off the booking. If that is impossible, you leave everything as it is."
            return Request(text, [], trip["reservation_id"])
        other = self.rng.choice(list(self.db["users"].values()))
        new = {**other["name"], "dob": other["dob"]}
        passengers = [new if i == leaves else {k: q[k] for k in ("first_name", "last_name", "dob")} for i, q in enumerate(trip["passengers"])]
        text = f"{name} cannot come on {self.called(trip)}. You want {new['first_name']} {new['last_name']}, born on {new['dob']}, to fly instead."
        return Request(
            text, [("update_reservation_passengers", {"reservation_id": trip["reservation_id"], "passengers": passengers})], trip["reservation_id"]
        )

    def move(self) -> Request:
        trip, method = self.ahead(), self.rng.choice(sorted(self.methods))
        turn = next(i for i, f in enumerate(trip["flights"]) if f["destination"] == trip["destination"]) + 1
        there, back = trip["flights"][:turn], trip["flights"][turn:]
        date = f"2024-05-{self.rng.randint(16, 30)}"
        outbound = not back or self.rng.random() < 0.5
        if (
            (outbound and back and date > back[0]["date"])
            or (not outbound and date < there[-1]["date"])
            or date in {f["date"] for f in (there if outbound else back)}
        ):
            raise LookupError("the days do not fit")
        ends = (trip["origin"], trip["destination"]) if outbound else (trip["destination"], trip["origin"])
        words, number = self.direct(*ends, date, trip["cabin"], len(trip["passengers"]))
        text = f"In {self.called(trip)}, you want to fly from {CITIES[ends[0]]} to {CITIES[ends[1]]} on May {int(date[-2:])} instead. You want {words} that day"
        text += f"{', and the way ' + ('back' if outbound else 'there') + ' stays as it is' if back else ''}."
        if trip["cabin"] == "basic_economy":
            return Request(
                f"{text} If that is impossible, you do not want to pay for another cabin either, and leave everything as it is.",
                [],
                trip["reservation_id"],
            )
        new = [{"flight_number": number, "date": date}]
        flights = [{"flight_number": f["flight_number"], "date": f["date"]} for f in (back if outbound else there)]
        flights = new + flights if outbound else flights + new
        arguments = {"reservation_id": trip["reservation_id"], "cabin": trip["cabin"], "flights": flights, "payment_id": method}
        return Request(
            f"{text} Any price difference goes to {self.money(method)}.", [("update_reservation_flights", arguments)], trip["reservation_id"]
        )

    def book(self) -> Request:
        flight = self.rng.choice(list(self.db["flights"].values()))
        date, cabin = f"2024-05-{self.rng.randint(16, 30)}", self.rng.choice(sorted(CABINS))
        people = [{**self.user["name"], "dob": self.user["dob"]}]
        if self.user["saved_passengers"] and self.rng.random() < 0.5:
            people.append({k: self.user["saved_passengers"][0][k] for k in ("first_name", "last_name", "dob")})
        words, number = self.direct(flight["origin"], flight["destination"], date, cabin, len(people))
        bags, insured = self.rng.randint(0, 2 + len(people)), self.rng.random() < 0.4
        nonfree = max(0, bags - FREE_BAGS[self.user["membership"]][cabin] * len(people))
        price = self.db["flights"][number]["dates"][date]["prices"][cabin]
        method = self.rng.choice([m for m, v in self.methods.items() if v["source"] == "credit_card"])
        arguments = {
            "user_id": self.user["user_id"],
            "origin": flight["origin"],
            "destination": flight["destination"],
            "flight_type": "one_way",
            "cabin": cabin,
            "flights": [{"flight_number": number, "date": date}],
            "passengers": people,
            "payment_methods": [{"payment_id": method, "amount": price * len(people) + 50 * nonfree + 30 * len(people) * insured}],
            "total_baggages": bags,
            "nonfree_baggages": nonfree,
            "insurance": "yes" if insured else "no",
        }
        who = "yourself" if len(people) == 1 else f"yourself and {people[1]['first_name']} {people[1]['last_name']}, who is in your profile"
        text = f"You want to book a one-way trip from {CITIES[flight['origin']]} to {CITIES[flight['destination']]} on May {int(date[-2:])} for {who}, in {CABINS[cabin]}. You want {words}. "
        text += f"You bring {bags or 'no'} checked bag{'' if bags == 1 else 's'} in total, and you want {'travel' if insured else 'no travel'} insurance. You pay everything with {self.money(method)}."
        return Request(text, [("book_reservation", arguments)], "")


CABINS = {"basic_economy": "basic economy", "economy": "economy", "business": "business"}
KINDS = {
    "retail": ["exchange", "exchange", "modify", "modify", "give_back", "give_back", "return_or_exchange", "cancel", "cancel", "address", "payment"],
    "retail hard": [
        *["exchange"] * 3,
        *["modify"] * 3,
        *["give_back"] * 2,
        *["return_or_exchange", "cancel", "cancel_several", "address", "payment"],
    ],
    "airline": ["bags", "bags", "cancel", "cancel", "cabin", "cabin", "passenger", "move", "move", "book"],
}


def invent(db: dict, user_id: str, rng: random.Random, domain: str = "retail", hard: bool = False) -> dict | None:
    """One customer with one to three requests, or None if the draw does not fit this customer."""
    knows_numbers = rng.random() < 0.5
    shop = (Shop if domain == "retail" else Airline)(db, user_id, rng, knows_numbers, hard)
    sort = f"{domain} hard" if hard else domain
    size = rng.choice({"retail": [1, 2, 2, 3], "retail hard": [2, 2, 3, 3], "airline": [1, 1, 2, 2], "airline hard": [2, 2, 3]}[sort])
    requests: list[Request] = []
    for kind in rng.sample(KINDS.get(sort, KINDS[domain]), size):
        try:
            r = getattr(shop, kind)()
        except (LookupError, ValueError):  # includes an empty choice: this customer has no such order
            return None
        if r.order in [q.order for q in requests] or (kind == "cancel_several" and requests):
            return None  # the second case: it would touch orders that an earlier request is about
        requests.append(r)
    name, home = shop.user["name"], shop.user["address"]
    if domain == "airline":
        known, unknown = f"You are {name['first_name']} {name['last_name']}. Your user id is {user_id}.", ""
        login = ("get_user_details", {"user_id": user_id})
    elif rng.random() < 0.7:
        known, unknown = f"You are {name['first_name']} {name['last_name']} in zip code {home['zip']}.", "You do not remember your email address."
        login = ("find_user_id_by_name_zip", {**name, "zip": home["zip"]})
    else:
        known, unknown = f"You are {name['first_name']} {name['last_name']}. Your email is {shop.user['email']}.", "You do not remember your user id."
        login = ("find_user_id_by_email", {"email": shop.user["email"]})
    if not knows_numbers:
        unknown = f"{unknown} You do not remember any {'order' if domain == 'retail' else 'reservation'} number.".strip()
    manner = rng.choice(MANNERS)
    if len(requests) > 1 and rng.random() < 0.5:
        manner += " You bring up your requests one at a time, each when the one before is settled."
    return {
        "user_scenario": {
            "persona": None,
            "instructions": {
                "task_instructions": f"{manner} You want nothing else than what is described here.",
                "domain": domain,
                "reason_for_call": " ".join(r.text for r in requests),
                "known_info": known,
                "unknown_info": unknown or None,
            },
        },
        "answer": [login, *(a for r in requests for a in r.actions)],
    }


def for_exam(user_id: str) -> bool:
    """Every fifth customer is kept for the exam. No model learns from a conversation with one of them."""
    return int(hashlib.sha256(f"exam/{user_id}".encode()).hexdigest(), 16) % 5 == 0


def mentioned(tasks: list[dict], db: dict) -> set[str]:
    """Customers who occur in a task, by id, by name, or by one of their orders or reservations."""
    text = json.dumps(tasks)
    records = {**db.get("orders", {}), **db.get("reservations", {})}
    found = {records[o]["user_id"] for o in re.findall(r"#W\d+|\b[A-Z0-9]{6}\b", text) if o in records}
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
    p.add_argument("--domain", choices=["retail", "airline"], default="retail")
    p.add_argument("--hard", action="store_true", help="more requests for each customer, and more ways to get them wrong")
    p.add_argument("--exam", action="store_true", help="tasks for the exam, with customers that no practice task has")
    p.add_argument("--label", default="", help="goes into the ids, to tell apart sets made with different seeds")
    p.add_argument("--count", type=int, default=400)
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--out", type=Path, required=True)
    a = p.parse_args()
    folder = DATA / "tau2" / "domains" / a.domain
    db = json.loads((folder / "db.json").read_text())
    kept_apart = {*task_ids(DATA, a.domain, "test"), *task_ids(DATA, a.domain, "dev")}
    reserved = mentioned([t for t in json.loads((folder / "tasks.json").read_text()) if a.exam or t["id"] in kept_apart], db)
    users = sorted(u for u in set(db["users"]) - reserved if for_exam(u) == a.exam)
    rng = random.Random(a.seed)
    tasks, thrown_away = [], 0
    while len(tasks) < a.count:
        draw = invent(db, rng.choice(users), rng, a.domain, a.hard)
        if draw is None:
            continue
        shop = registry.get_env_constructor(a.domain)()
        try:
            for tool, arguments in draw["answer"]:
                shop.use_tool(tool, **arguments)
        except ValueError:
            thrown_away += 1
            continue
        actions = [{"action_id": f"{len(tasks)}_{i}", "name": n, "arguments": v, "info": None} for i, (n, v) in enumerate(draw.pop("answer"))]
        criteria = {"actions": actions, "communicate_info": [], "nl_assertions": None, "reward_basis": ["DB"]}
        tasks.append(
            {
                "id": f"{'exam' if a.exam else 'new'}-{a.label}{'' if a.domain == 'retail' else 'a'}{'h' if a.hard else ''}{len(tasks):04d}",
                "description": None,
                **draw,
                "initial_state": None,
                "evaluation_criteria": criteria,
            }
        )
    a.out.write_text(json.dumps(tasks, indent=1))
    changes = [sum(not x["name"].startswith(("find_", "get_")) for x in t["evaluation_criteria"]["actions"]) for t in tasks]
    print(
        f"{len(tasks)} tasks, {len(users)} customers to draw from, {len(reserved)} kept apart, {thrown_away} thrown away, changes per task:",
        {n: changes.count(n) for n in sorted(set(changes))},
    )


if __name__ == "__main__":
    main()
