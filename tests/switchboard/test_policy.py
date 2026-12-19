"""Who decides: the rules that send a case to a person, checked on both sides of each line."""

from __future__ import annotations

import pytest

from switchboard.agents.policy import escalation_reason, needs_policy, proposed_refund


def triage(*intents, escalation="none"):
    return {"intents": list(intents), "escalation": escalation}


def ok(tool, data):
    return {"tool": tool, "args": {"order_id": "FH-1"}, "ok": True, "data": data, "error": None}


def parcel(idle=0, international=False, delivered_hours=None, late=0):
    return {
        "business_days_since_last_scan": idle, "international": international, "delivered_at": "x" if delivered_hours is not None else None,
        "hours_since_delivery": delivered_hours, "delivered_late_by_business_days": late,
    }  # fmt: skip


def tracking(status="shipped", **kw):
    return ok("track_order", {"status": status, "shipments": [parcel(**kw)]})


def order(status="delivered", sku="X", payment="visa", shipments=(), **kw):
    items = [{"sku": sku, "unit_price": 149.0, "quantity": 1}]
    return ok("get_order", {"status": status, "items": items, "payment": {"method": payment}, "shipments": list(shipments), **kw})


def returns(reason_code):
    return ok("check_return_eligibility", {"items": [{"reason_code": reason_code}]})


def claims(reason):
    return {"needs_specialist": reason}


@pytest.mark.parametrize(("intents", "results", "reason"), [
    (["order_status"], [tracking(idle=4)], None),
    (["order_status"], [tracking(idle=5)], "lost_parcel"),
    (["order_status"], [tracking(idle=9, international=True)], None),
    (["order_status"], [tracking(idle=10, international=True)], "lost_parcel"),
    (["missing_parcel"], [tracking(delivered_hours=47)], None),
    (["missing_parcel"], [tracking(delivered_hours=49)], "lost_parcel"),
    (["order_status"], [tracking(delivered_hours=49)], None),
    (["address_change"], [tracking(idle=9)], None),
    (["return_request"], [returns("PAYMENT_DISPUTE_OPEN")], "payment_dispute"),
])  # fmt: skip
def test_the_data_decides(intents, results, reason):
    assert escalation_reason(triage=triage(*intents), report=None, tool_results=results) == reason


@pytest.mark.parametrize(("claim", "results", "accepted"), [
    ("recall", [order(sku="FH-STV-220")], True),
    ("recall", [order(sku="FH-STV-221")], False),
    ("return_review", [returns("REQUIRES_SPECIALIST")], True),
    ("return_review", [returns("FINAL_SALE")], False),
    ("cancel_review", [order(status="processing")], True),
    ("cancel_review", [order(status="placed", payment="pay_in_4")], True),
    ("cancel_review", [order(status="packed")], False),
    ("redirect", [order(status="shipped")], True),
    ("redirect", [order(status="packed")], False),
    ("late_delivery", [tracking(delivered_hours=100, late=1)], True),
    ("late_delivery", [tracking(delivered_hours=100, late=0)], False),
    ("lost_parcel", [tracking(idle=3)], False),
    ("price_adjustment", [order()], True),
    ("price_match", [], True),
    ("price_match", [order()], False),
    ("refund_decision", [order()], True),
    ("refund_decision", [order(), ok("create_return_request", {})], False),
    ("none", [], False),
])  # fmt: skip
def test_a_models_request_counts_only_if_the_data_agrees(claim, results, accepted):
    assert escalation_reason(triage=triage("refund_request"), report=claims(claim), tool_results=results) == (claim if accepted else None)


def test_what_the_customer_says_outright_comes_first():
    assert escalation_reason(triage=triage("order_status", escalation="safety"), report=None, tool_results=[tracking(idle=9)]) == "safety"


def test_a_refusal_that_needs_a_specialist_reaches_one():
    refused = {"tool": "cancel_order", "args": {}, "ok": False, "data": None, "error": {"code": "REQUIRES_SPECIALIST", "requires_specialist": True}}
    assert escalation_reason(triage=triage("cancel_order"), report=claims("none"), tool_results=[refused]) == "cancel_review"


def test_policies_are_searched_unless_order_data_is_enough():
    assert not needs_policy(triage("order_status"))
    assert needs_policy(triage("order_status", "loyalty"))
    assert needs_policy(triage("out_of_scope"))
    assert needs_policy(triage("smalltalk", escalation="safety"))


def test_refund_amounts_come_from_the_order():
    assert proposed_refund("recall", [order(sku="FH-STV-220")]).amount == 149.0
    late = order(shipping_method="overnight", shipping_cost=29.95)
    assert proposed_refund("late_delivery", [late]).amount == 29.95
    assert proposed_refund("warranty", [late]) is None
