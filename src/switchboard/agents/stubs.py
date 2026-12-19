"""A rule-based stand-in for the model, so the whole system runs without a key.

Tests, the load test and the demo use it. It recognises a few keywords, calls the obvious tool and
writes a plain reply from what it got back. It is not meant to be clever, only to drive every path
of the graph in a predictable way.
"""

from __future__ import annotations

import json
import re
from html import unescape

from switchboard.llm import Request, ToolCall

_KEYWORDS = [
    ("cancel", "cancel_order"), ("address", "address_change"), ("return", "return_request"), ("refund", "refund_request"), ("recall", "recall"),
    ("not received", "missing_parcel"), ("points", "loyalty"), ("where is", "order_status"), ("track", "order_status"), ("arrive", "order_status"),
]  # fmt: skip
_ESCALATE = [("burn", "safety"), ("injur", "safety"), ("lawyer", "legal"), ("real person", "human_request"), ("damaged", "damaged_or_wrong_item")]
_ORDER_INTENTS = {"cancel_order", "address_change", "return_request", "refund_request", "recall", "missing_parcel", "order_status", "loyalty"}


def _block(request: Request, source: str) -> str:
    text = request.input[0]["content"]
    match = re.search(rf'<data source="{re.escape(source)}">\n(.*?)\n</data>', text, re.S)
    return unescape(match.group(1)) if match else ""


def _results(request: Request) -> list[tuple[str, dict]]:
    """(tool, result) for every call made so far in this step."""
    names = {i["call_id"]: i["name"] for i in request.input if i.get("type") == "function_call"}
    outputs = [i for i in request.input if i.get("type") == "function_call_output"]
    return [(names[o["call_id"]], json.loads(unescape(o["output"].split("\n", 1)[1].rsplit("\n", 1)[0]))) for o in outputs]


def triage(request: Request) -> dict:
    message, earlier = _block(request, "latest customer message").lower(), _block(request, "earlier messages").lower()
    intents = [intent for word, intent in _KEYWORDS if word in message]
    if not intents and earlier:
        intents = [intent for word, intent in _KEYWORDS if word in earlier]
    question = "?" in message and not re.search(r"fh-\d{6}", message)
    return {
        "intents": intents or ["policy_question"],
        "escalation": next((reason for word, reason in _ESCALATE if word in message), "none"),
        "needs_knowledge": not intents or question,
        "needs_action": bool(set(intents) & _ORDER_INTENTS),
        "search_queries": [message[:80]],
        "language": "en",
    }


def knowledge(request: Request) -> dict:
    text = request.input[0]["content"]
    match = re.search(r'<data source="passage ([^"]+)">\n[^\n]*\n(.*?)\n</data>', text, re.S)
    passage_id, body = match.group(1), unescape(match.group(2))
    question = set(re.findall(r"[a-z]{4,}", _block(request, "latest customer message").lower()))
    if not question & set(re.findall(r"[a-z]{4,}", body.lower())):
        return {"facts": [], "answerable": False, "missing": "this topic"}
    sentence = re.split(r"(?<=[.:])\s", body)[0]
    return {"facts": [{"fact": " ".join(sentence.split()), "passage_id": passage_id, "quote": sentence}], "answerable": True, "missing": None}


def action(request: Request) -> dict | list[ToolCall]:
    message, earlier = _block(request, "latest customer message"), _block(request, "earlier messages")
    everything = f"{earlier}\n{message}"
    results = _results(request)
    done = dict(results)
    orders = re.findall(r"FH-\d{6}", everything.upper())

    def report(findings: str, question: str | None = None, needs: str = "none") -> dict:
        return {"findings": findings, "question": question, "needs_specialist": needs, "resolved": question is None and needs == "none"}

    def call(name: str, **args: object) -> list[ToolCall]:
        return [ToolCall(f"call_{len(results) + 1}", name, args)]

    if results and "error" in results[-1][1]:
        return report(results[-1][1]["error"]["message"])
    text = everything.lower()
    if "points" in text and "get_loyalty_status" not in done:
        return call("get_loyalty_status")
    if "points" in text:
        return report(f"The customer has {done['get_loyalty_status']['points']} points.")
    if not orders:
        if "find_orders" not in done:
            return call("find_orders", limit=3)
        return report("The order is not clear.", "Which order number is this about?")
    order_id = orders[-1]
    if "cancel" in text:
        return report(f"Order {order_id} was cancelled.") if "cancel_order" in done else call("cancel_order", order_id=order_id)
    if "address" in text:
        address = re.search(r"(\d+ [\w ]+?), ([\w ]+), ([A-Z]{2}) (\d{5})", everything)
        if not address:
            return report("The new address is missing.", "What is the full new address, with city, state and ZIP code?")
        if "update_shipping_address" in done:
            return report(f"Order {order_id} now ships to {address[1]}, {address[2]}.")
        return call("update_shipping_address", order_id=order_id, line1=address[1], city=address[2], state=address[3], postal_code=address[4])
    if "recall" in text:
        return report("Checked the order for the recalled stove.", needs="recall") if "get_order" in done else call("get_order", order_id=order_id)
    if "return" in text or "refund" in text:
        if "check_return_eligibility" not in done:
            return call("check_return_eligibility", order_id=order_id)
        item = done["check_return_eligibility"]["items"][0]
        if item["assistant_can_open"] and "create_return_request" not in done:
            return call("create_return_request", order_id=order_id, skus=[item["sku"]], reason="did_not_fit")
        return report(
            f"Return opened for {item['item']}." if item["assistant_can_open"] else item["reason"],
            needs="none" if item["assistant_can_open"] or not item["eligible"] else "return_review",
        )
    if "track_order" not in done:
        return call("track_order", order_id=order_id)
    return report(f"Order {order_id} is {done['track_order']['status']}.")


def compose(request: Request) -> dict:
    if request.schema.__name__ == "Handoff":
        message = _block(request, "latest customer message")
        return {
            "summary": f"The customer wrote: {message[:300]}. The order details that were found are attached.",
            "recommended_action": "No recommendation",
        }
    handed = _block(request, "handed to a specialist")
    if handed:
        return {"reply": f"A specialist has your case and will reply {json.loads(handed)['response_time']}.", "citations": []}
    parts, citations = [], []
    if report := _block(request, "order handler's report"):
        report = json.loads(report)
        parts.append(report["question"] or report["findings"])
    if policy := _block(request, "policy facts"):
        policy = json.loads(policy)
        parts += [f["fact"] for f in policy["facts"]] or ["I don't have information about that."]
        citations = [f["passage_id"] for f in policy["facts"]]
    return {"reply": " ".join(parts) or "How can I help with your Fernhill order?", "citations": citations}


STUBS = {
    "triage": triage,
    "knowledge": knowledge,
    "action": action,
    "compose": compose,
    "review": lambda request: {"reasoning": "stub", "verdict": "approve", "issues": []},
    "memory": lambda request: {"facts": []},
}
