"""When a person must decide, as code.

The models describe the situation. Whether that means a specialist, which queue gets the case, how
urgent it is and what refund to propose is settled here, from tool results, so the same case is
always handled the same way.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

LOST_AFTER_BUSINESS_DAYS = 5
LOST_AFTER_BUSINESS_DAYS_INTERNATIONAL = 10
NOT_RECEIVED_AFTER_HOURS = 48
RECALLED_SKU = "FH-STV-220"
ASKS_FOR_MONEY = {"refund_request", "late_delivery", "price_adjustment", "payment_problem"}

# reason -> (queue, priority)
ROUTES: dict[str, tuple[str, Literal["normal", "urgent"]]] = {
    "safety": ("safety", "urgent"),
    "recall": ("safety", "urgent"),
    "account_compromised": ("account_security", "urgent"),
    "cancel_review": ("general", "urgent"),  # the order may ship before anyone looks
    "account_change": ("account_security", "normal"),
    "identity_check": ("account_security", "normal"),
    "privacy": ("privacy", "normal"),
    "payment_dispute": ("payments", "normal"),
    "double_charge": ("payments", "normal"),
    "price_adjustment": ("payments", "normal"),
    "price_match": ("payments", "normal"),
    **dict.fromkeys(
        ("legal", "human_request", "damaged_or_wrong_item", "warranty", "lost_parcel", "late_delivery", "return_review", "redirect", "refund_decision",
         "unresolved", "system_failure"), ("general", "normal")),
}  # fmt: skip


# What order data alone can answer. Everything else also searches the policies, whatever the triage step thought.
ORDER_DATA_IS_ENOUGH = {"order_status", "address_change", "cancel_order", "smalltalk"}


def needs_policy(triage: dict) -> bool:
    return triage["escalation"] not in {"none", "human_request"} or not set(triage["intents"]) <= ORDER_DATA_IS_ENOUGH


@dataclass(frozen=True)
class Refund:
    """A refund for a specialist to approve, with the amount worked out from the order."""

    order_id: str
    amount: float
    reason: str


def _latest(tool_results: list[dict], tool: str) -> dict[str, dict]:
    """The most recent successful result of a tool for each order."""
    return {r["args"].get("order_id", ""): r["data"] for r in tool_results if r["tool"] == tool and r["ok"]}


def parcels(tool_results: list[dict]) -> list[dict]:
    views = {**_latest(tool_results, "get_order"), **_latest(tool_results, "track_order")}
    return [s for view in views.values() for s in view["shipments"]]


def _is_lost(shipment: dict, says_not_received: bool) -> bool:
    if shipment["delivered_at"]:
        return says_not_received and shipment["hours_since_delivery"] > NOT_RECEIVED_AFTER_HOURS
    limit = LOST_AFTER_BUSINESS_DAYS_INTERNATIONAL if shipment["international"] else LOST_AFTER_BUSINESS_DAYS
    return shipment["business_days_since_last_scan"] >= limit


def escalation_reason(*, triage: dict, report: dict | None, tool_results: list[dict]) -> str | None:
    """Why a specialist must take this case, or None.

    In order: what the customer said outright, what the tracking data shows, what a tool refused, and
    last what the model asked for, which counts only if the tool data does not contradict it.
    """
    if triage["escalation"] != "none":
        return triage["escalation"]
    intents = set(triage["intents"])
    shipments = parcels(tool_results)
    orders = [*_latest(tool_results, "get_order").values(), *_latest(tool_results, "track_order").values()]
    items = [i for r in _latest(tool_results, "check_return_eligibility").values() for i in r["items"]]

    if intents & {"order_status", "missing_parcel"} and any(_is_lost(s, "missing_parcel" in intents) for s in shipments):
        return "lost_parcel"
    if "return_request" in intents and any(i["reason_code"] == "PAYMENT_DISPUTE_OPEN" for i in items):
        return "payment_dispute"
    for result in tool_results:
        error = result["error"]
        if error and error["requires_specialist"]:
            if error["code"] == "PAYMENT_DISPUTE_OPEN":
                return "payment_dispute"
            if error["code"] == "VERIFICATION_LOCKED":
                return "identity_check"
            return {"cancel_order": "cancel_review", "update_shipping_address": "redirect"}.get(result["tool"], "return_review")

    claimed = (report or {}).get("needs_specialist", "none")
    supported_by_data = {
        "none": False,
        # With tracking data at hand, the rule above has already decided. Only a missing item is left for a person to judge.
        "lost_parcel": not shipments or ("missing_parcel" in intents and not any(_is_recent_delivery(s) for s in shipments)),
        "recall": any(i["sku"] == RECALLED_SKU for o in orders for i in o.get("items", [])),
        "late_delivery": not shipments or any(s.get("delivered_late_by_business_days") for s in shipments),
        "return_review": any(i["reason_code"] == "REQUIRES_SPECIALIST" for i in items),
        "cancel_review": any(o["status"] == "processing" or o.get("payment", {}).get("method") == "pay_in_4" for o in orders),
        "redirect": any(o["status"] == "shipped" for o in orders),
        "price_match": not orders,  # only before ordering
        # The refund of a return that was just opened follows by itself.
        "refund_decision": bool(intents & ASKS_FOR_MONEY) and not any(r["tool"] == "create_return_request" and r["ok"] for r in tool_results),
    }
    return claimed if supported_by_data.get(claimed, True) else None


def _is_recent_delivery(shipment: dict) -> bool:
    return bool(shipment["delivered_at"]) and shipment["hours_since_delivery"] <= NOT_RECEIVED_AFTER_HOURS


def proposed_refund(reason: str, tool_results: list[dict]) -> Refund | None:
    """Only where policy fixes the amount. Anything else is the specialist's judgement."""
    for order_id, order in _latest(tool_results, "get_order").items():
        if reason == "recall":
            price = sum(i["unit_price"] * i["quantity"] for i in order["items"] if i["sku"] == RECALLED_SKU)
            if price:
                return Refund(order_id, round(price, 2), "Recall of the Emberlight stove: full refund of the purchase price.")
        if reason == "late_delivery" and order["shipping_method"] in {"expedited", "overnight"} and order["shipping_cost"]:
            return Refund(
                order_id, order["shipping_cost"], f"{order['shipping_method'].title()} delivery arrived late: refund of the shipping charge."
            )
    return None
