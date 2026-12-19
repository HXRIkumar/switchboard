"""The commerce and helpdesk MCP servers.

Tool descriptions are written for the model that reads them: what the tool is for, when to use it
and what it will refuse. Errors are JSON with a stable code and the next step, so the model can
recover instead of retrying the same call. Anything unexpected is masked.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Awaitable
from typing import Annotated, Any, Literal

from fastmcp import Context, FastMCP
from fastmcp.exceptions import ToolError
from fastmcp.server.auth import require_scopes
from pydantic import Field

from fernhill.errors import DomainError
from switchboard.mcp.auth import claims, verifier

logging.getLogger("fastmcp.server.server").setLevel(logging.CRITICAL)  # a refusal is an ordinary result here, not an error to log

READ = {"readOnlyHint": True}
WRITE = {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": True}
DESTRUCTIVE = {"readOnlyHint": False, "destructiveHint": True, "idempotentHint": True}

OrderId = Annotated[str, Field(pattern=r"^FH-\d{6}$", description="Order number, such as FH-123456.")]
BillingPostalCode = Annotated[
    str | None,
    Field(description="Only when the customer writes from a different email address and has given the billing ZIP or postal code themselves."),
]


async def run(operation: Awaitable[Any]) -> Any:
    """Await a store operation and turn its refusals into errors the model can act on."""
    try:
        return await operation
    except DomainError as e:
        error = {
            "code": e.code,
            "message": e.message,
            "next_step": e.next_step,
            "requires_specialist": e.requires_specialist,
            "retryable": e.retryable,
        }
        raise ToolError(json.dumps(error)) from None


def idempotency_key(ctx: Context) -> str | None:
    """Set by the platform in the call's metadata, where the model can neither see nor choose it."""
    return (ctx.request_context.meta or {}).get("idempotency_key")


def _without_scan_history(view: dict) -> dict:
    """The last scan and the derived day counts answer every tracking question; the full history only costs tokens."""
    for shipment in view["shipments"]:
        shipment.pop("events", None)
    if "points_earned" in view:  # two bare fields read as "add these to the balance"
        earned, posted = view.pop("points_earned"), view.pop("points_posted")
        view["loyalty_points"] = {"earned_on_this_order": earned, "already_included_in_balance": posted}
    return view


def commerce_server(backend: Any, secret: str) -> FastMCP:
    mcp = FastMCP("fernhill-commerce", auth=verifier("commerce", secret), mask_error_details=True)
    read, write, refund = (require_scopes(f"commerce:{s}") for s in ("read", "write", "refund"))

    def who(billing_postal_code: str | None = None) -> dict:
        return {"requester_email": claims()["email"], "billing_postal_code": billing_postal_code}

    @mcp.tool(auth=read, annotations=READ)
    async def find_orders(limit: Annotated[int, Field(ge=1, le=10, description="How many recent orders to list.")] = 5) -> dict:
        """List this customer's most recent orders with status, total and items. Use it when they give no order number."""
        return await run(backend.list_orders(claims()["email"], limit=limit))

    @mcp.tool(auth=read, annotations=READ)
    async def get_order(order_id: OrderId, billing_postal_code: BillingPostalCode = None) -> dict:
        """Read one order: status, items with SKUs, totals, payment method, address, shipments and returns."""
        return _without_scan_history(await run(backend.get_order(order_id, **who(billing_postal_code))))

    @mcp.tool(auth=read, annotations=READ)
    async def track_order(
        order_id: OrderId,
        postal_code: Annotated[str | None, Field(description="Only if the sender is not the account holder and gave a postal code.")] = None,
    ) -> dict:
        """Delivery status of an order: each parcel's last scan, business days since it, promised and delivered dates, and backorder dates."""
        return _without_scan_history(await run(backend.track_order(order_id, requester_email=claims()["email"], postal_code=postal_code)))

    @mcp.tool(auth=read, annotations=READ)
    async def check_return_eligibility(order_id: OrderId, billing_postal_code: BillingPostalCode = None) -> dict:
        """For every item on an order: whether it can be returned, why not, when its window ends, the return fee, the conditions,
        and whether the assistant may open the return or a specialist must. Always call this before talking about a specific return."""
        view = await run(backend.check_return_eligibility(order_id, **who(billing_postal_code)))
        for item in view["items"]:  # the fee is for the label, and parcel items sent back together share one
            item["return_label_fee"] = item.pop("return_fee")
        return view | {"fee_note": "One label fee covers all parcel items returned together. Freight items have their own fee."}

    @mcp.tool(auth=read, annotations=READ)
    async def get_loyalty_status() -> dict:
        """This customer's Trailhead Rewards tier, points, expiry date and distance to the next tier."""
        return await run(backend.get_loyalty(claims()["email"]))

    @mcp.tool(auth=read, annotations=READ)
    async def search_products(query: str, limit: Annotated[int, Field(ge=1, le=10)] = 5) -> dict:
        """Search the catalogue by words in the name, category or description. Returns price, sizes, colours and description."""
        return await run(backend.search_products(query, limit=limit))

    @mcp.tool(auth=write, annotations=WRITE)
    async def create_return_request(
        ctx: Context,
        order_id: OrderId,
        skus: Annotated[list[str], Field(min_length=1, description="SKUs of the items to return, exactly as listed on the order.")],
        reason: Literal["did_not_fit", "changed_mind", "not_as_expected", "ordered_by_mistake", "other"],
        customer_confirmed_condition: Annotated[
            bool, Field(description="True only if the customer has said in this conversation that the item is unopened and unused.")
        ] = False,
        billing_postal_code: BillingPostalCode = None,
    ) -> dict:
        """Open a return and create its label. Only for items check_return_eligibility marks assistant_can_open, and only when the
        customer has asked for the return. It never issues a refund. Damaged, defective or wrong items go to a specialist instead."""
        opened = await run(
            backend.create_return_request(
                order_id,
                skus,
                reason,
                role=claims()["actor"],
                customer_confirmed_condition=customer_confirmed_condition,
                idempotency_key=idempotency_key(ctx),
                **who(billing_postal_code),
            )
        )
        opened["ship_by"] = opened.pop("expires_at")[:10]
        return opened

    @mcp.tool(auth=write, annotations=WRITE)
    async def update_shipping_address(
        ctx: Context,
        order_id: OrderId,
        line1: Annotated[str, Field(min_length=3, max_length=120)],
        city: Annotated[str, Field(min_length=2, max_length=80)],
        postal_code: Annotated[str, Field(min_length=3, max_length=12)],
        state: Annotated[str | None, Field(max_length=30, description="State or province code, such as CO.")] = None,
        line2: Annotated[str | None, Field(max_length=80)] = None,
        country: Annotated[str, Field(pattern=r"^[A-Z]{2}$", description="Two-letter country code.")] = "US",
        billing_postal_code: BillingPostalCode = None,
    ) -> dict:
        """Change where an order ships. Works only while it is placed or processing, and only within the same country. Copy the
        address exactly as the customer wrote it; if any part is missing, ask for it instead of filling it in."""
        address = {"line1": line1, "line2": line2, "city": city, "state": state, "postal_code": postal_code, "country": country}
        return await run(
            backend.update_shipping_address(
                order_id, address, role=claims()["actor"], idempotency_key=idempotency_key(ctx), **who(billing_postal_code)
            )
        )

    @mcp.tool(auth=write, annotations=DESTRUCTIVE)
    async def cancel_order(ctx: Context, order_id: OrderId, billing_postal_code: BillingPostalCode = None) -> dict:
        """Cancel a whole order. Cannot be undone. Works while it is placed or backordered; a processing order needs a specialist.
        Only when the customer has clearly asked to cancel this order."""
        return await run(
            backend.cancel_order(
                order_id, "customer request", role=claims()["actor"], idempotency_key=idempotency_key(ctx), **who(billing_postal_code)
            )
        )

    @mcp.tool(auth=refund, annotations=DESTRUCTIVE)
    async def issue_refund(ctx: Context, order_id: OrderId, amount: Annotated[float, Field(gt=0)], reason: str) -> dict:
        """Refund money to the original payment method. The token names the specialist who approved it."""
        await run(backend.get_order(order_id, **who()))  # the approval is for this customer's order, not just any order
        c = claims()
        return await run(backend.issue_refund(order_id, amount, reason, role=c["actor"], approved_by=c["sub"], idempotency_key=idempotency_key(ctx)))

    return mcp


def helpdesk_server(backend: Any, secret: str) -> FastMCP:
    mcp = FastMCP("fernhill-helpdesk", auth=verifier("helpdesk", secret), mask_error_details=True)
    read, write, decide = (require_scopes(f"helpdesk:{s}") for s in ("read", "write", "decide"))

    @mcp.tool(auth=read, annotations=READ)
    async def get_customer_context() -> dict:
        """The helpdesk's contact record, specialist notes and recent tickets for this customer."""
        return await run(backend.get_customer_context(claims()["email"]))

    @mcp.tool(auth=write, annotations=WRITE)
    async def create_ticket(ctx: Context, subject: str, message: str, channel: str = "chat") -> dict:
        """Open a ticket for this conversation."""
        return await run(backend.create_ticket(claims()["email"], subject, message, channel=channel, idempotency_key=idempotency_key(ctx)))

    @mcp.tool(auth=write, annotations=WRITE)
    async def add_message(ctx: Context, author: Literal["customer", "assistant"], body: str) -> dict:
        """Add a message to this conversation's ticket."""
        return await run(backend.add_message(claims()["ticket"], author, body, idempotency_key=idempotency_key(ctx)))

    @mcp.tool(auth=write, annotations=WRITE)
    async def update_ticket(ctx: Context, status: Literal["open", "pending_customer", "solved"], add_tags: list[str] | None = None) -> dict:
        """Set the status of this conversation's ticket."""
        return await run(backend.update_ticket(claims()["ticket"], status=status, add_tags=add_tags, idempotency_key=idempotency_key(ctx)))

    @mcp.tool(auth=write, annotations=WRITE)
    async def escalate_ticket(
        ctx: Context,
        queue: Literal["general", "payments", "safety", "account_security", "privacy"],
        priority: Literal["normal", "urgent"],
        reason_code: str,
        summary: str,
        recommended_action: str | None = None,
        facts: dict | None = None,
    ) -> dict:
        """Hand this conversation's ticket to a specialist queue. Returns the response deadline."""
        return await run(
            backend.escalate_ticket(
                claims()["ticket"],
                queue=queue,
                priority=priority,
                reason_code=reason_code,
                summary=summary,
                recommended_action=recommended_action,
                facts=facts,
                idempotency_key=idempotency_key(ctx),
            )
        )

    @mcp.tool(auth=decide, annotations=WRITE)
    async def record_decision(ctx: Context, decision: str, reply: str) -> dict:
        """Record a specialist's decision on this ticket and the reply the customer gets. The token names the specialist."""
        c = claims()
        return await run(
            backend.record_decision(
                c["ticket"], specialist=c["sub"], decision=decision, reply=reply, role=c["actor"], idempotency_key=idempotency_key(ctx)
            )
        )

    return mcp
