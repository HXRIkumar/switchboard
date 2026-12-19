"""The async interface the rest of the system uses to reach Fernhill's two systems.

Switchboard never imports the service classes. It talks to a port: an object with async
methods named after the service's public operations. There are two kinds. The in-process
adapters here call a service object directly, which is what tests and evals use (a fresh,
isolated system per case, no sockets). The HTTP clients in `fernhill.client` call the same
operations over the REST APIs, which is what a deployment uses. Both raise the same
`fernhill.errors.DomainError` subclasses, so callers cannot tell them apart.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from fernhill.commerce.service import CommerceService
from fernhill.helpdesk.service import HelpdeskService

COMMERCE_OPERATIONS = (
    "list_orders",
    "get_order",
    "track_order",
    "get_product",
    "search_products",
    "get_loyalty",
    "get_customer_by_email",
    "check_return_eligibility",
    "create_return_request",
    "update_shipping_address",
    "cancel_order",
    "issue_refund",
)
HELPDESK_OPERATIONS = (
    "get_customer_context",
    "get_ticket",
    "list_queue",
    "create_ticket",
    "add_message",
    "add_internal_note",
    "update_ticket",
    "escalate_ticket",
    "add_customer_note",
    "record_decision",
)


class _InProcess:
    """Exposes a service's operations as coroutines. Calls are fast and local, so they run inline."""

    operations: tuple[str, ...] = ()

    def __init__(self, service: Any) -> None:
        self.service = service

    def __getattr__(self, name: str) -> Callable[..., Awaitable[Any]]:
        if name not in self.operations:
            raise AttributeError(name)
        method = getattr(self.service, name)

        async def call(*args: Any, **kwargs: Any) -> Any:
            return method(*args, **kwargs)

        call.__name__ = name
        return call


class InProcessCommerce(_InProcess):
    operations = COMMERCE_OPERATIONS

    def __init__(self, service: CommerceService | None = None) -> None:
        super().__init__(service or CommerceService())


class InProcessHelpdesk(_InProcess):
    operations = HELPDESK_OPERATIONS

    def __init__(self, service: HelpdeskService | None = None) -> None:
        super().__init__(service or HelpdeskService())
