"""How the agents and the platform call tools.

A `Toolbox` holds a connection to each MCP server and makes every call the same way: mint a token
for the principal, derive the idempotency key, retry only what a retry can fix, and report the
call to the trace. The servers run in this process by default, over the same HTTP application and
the same token checks as a deployment, so tests and evals exercise the real boundary.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import random
import time
import uuid
from collections.abc import Callable
from contextvars import ContextVar
from dataclasses import asdict, dataclass
from typing import Any

import httpx2
from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport

from fernhill.ports import InProcessCommerce, InProcessHelpdesk
from switchboard.mcp.auth import Principal, Server, mint
from switchboard.mcp.servers import commerce_server, helpdesk_server

MAX_ATTEMPTS = 3
TIMEOUT_S = 10.0
READS = frozenset({"find_orders", "get_order", "track_order", "check_return_eligibility", "get_loyalty_status", "search_products"})
WRITES = frozenset({"create_return_request", "update_shipping_address", "cancel_order"})
AGENT_TOOLS = READS | WRITES  # what a model may ever be offered
HELPDESK = frozenset({"get_customer_context", "create_ticket", "add_message", "update_ticket", "escalate_ticket", "record_decision"})

tool_sink: ContextVar[Callable[[dict], None] | None] = ContextVar("tool_sink", default=None)
# Results this run already received before a crash, by idempotency key. A step that runs again must
# see the world as it was: re-reading an order after its own return would look like someone else's.
journal: ContextVar[dict[str, dict] | None] = ContextVar("tool_journal", default=None)


@dataclass
class ToolOutcome:
    call_id: str
    tool: str
    args: dict
    ok: bool
    data: dict | None = None
    error: dict | None = None  # code, message, next_step, requires_specialist, retryable
    duration_ms: float = 0.0
    attempts: int = 1
    replayed: bool = False  # the store had already applied this write
    key: str = ""

    def for_model(self) -> str:
        return json.dumps(self.data if self.ok else {"error": self.error}, ensure_ascii=False, separators=(",", ":"))


def idempotency_key(principal: Principal, tool: str, args: dict) -> str:
    """The same action in the same turn always gets the same key, so a retry or a crash-resume is a replay."""
    identity = [principal.conversation_id, principal.turn, tool, args]
    return hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()


class _LocalServer:
    """An MCP server's HTTP application, kept running in this event loop."""

    def __init__(self, server: Any) -> None:
        self.app = server.http_app(stateless_http=True, json_response=True)
        self._ready, self._stop = asyncio.Event(), asyncio.Event()
        self._task = asyncio.create_task(self._serve())

    async def _serve(self) -> None:
        async with self.app.router.lifespan_context(self.app):
            self._ready.set()
            await self._stop.wait()

    async def ready(self) -> None:
        await self._ready.wait()

    async def close(self) -> None:
        self._stop.set()
        await self._task

    def client(self, **kwargs: Any) -> httpx2.AsyncClient:
        return httpx2.AsyncClient(transport=httpx2.ASGITransport(app=self.app), **kwargs)


class Toolbox:
    def __init__(self, secret: str, urls: dict[Server, str], local: dict[Server, _LocalServer]) -> None:
        self._secret, self._urls, self._local = secret, urls, local
        self._definitions: list[dict] | None = None

    @classmethod
    async def start(cls, secret: str, *, commerce: Any = None, helpdesk: Any = None, urls: dict[Server, str] | None = None) -> Toolbox:
        """Use the servers at `urls` where given; run the others here over `commerce` and `helpdesk` (fresh systems by default)."""
        urls = dict(urls or {})
        local: dict[Server, _LocalServer] = {}
        if "commerce" not in urls:
            local["commerce"] = _LocalServer(commerce_server(commerce or InProcessCommerce(), secret))
        if "helpdesk" not in urls:
            local["helpdesk"] = _LocalServer(helpdesk_server(helpdesk or InProcessHelpdesk(), secret))
        for name, server in local.items():
            await server.ready()
            urls[name] = f"http://{name}.local/mcp"
        return cls(secret, urls, local)

    async def close(self) -> None:
        for server in self._local.values():
            await server.close()

    def _client(self, server: Server, principal: Principal) -> Client:
        local = self._local.get(server)
        transport = StreamableHttpTransport(
            self._urls[server],
            headers={"Authorization": f"Bearer {mint(principal, server, self._secret)}"},
            httpx_client_factory=local.client if local else None,
        )
        return Client(transport, timeout=TIMEOUT_S)

    async def definitions(self) -> list[dict]:
        """The agent tools as OpenAI function definitions, taken from the server so the two cannot drift."""
        if self._definitions is None:
            async with self._client("commerce", Principal("definitions@switchboard.local", "definitions")) as client:
                tools = await client.list_tools()
            self._definitions = [
                {"type": "function", "name": t.name, "description": t.description, "strict": True, "parameters": _strict(t.input_schema)}
                for t in sorted(tools, key=lambda t: t.name)
                if t.name in AGENT_TOOLS
            ]
        return self._definitions

    async def call(self, tool: str, args: dict, principal: Principal) -> ToolOutcome:
        server: Server = "helpdesk" if tool in HELPDESK else "commerce"
        args = {k: v for k, v in args.items() if v is not None}
        key = idempotency_key(principal, tool, args)
        if earlier := (journal.get() or {}).get(key):
            return ToolOutcome(**earlier)
        meta = {"idempotency_key": key}
        outcome = ToolOutcome(uuid.uuid4().hex[:12], tool, args, ok=False, key=key)
        _emit({"type": "tool.started", "call_id": outcome.call_id, "server": server, "tool": tool, "args": args, "actor": principal.actor})
        started = time.perf_counter()
        for attempt in range(1, MAX_ATTEMPTS + 1):
            outcome.attempts = attempt
            connection = self._client(server, principal)
            try:
                async with connection as client:
                    result = await client.call_tool(tool, args, meta=meta, raise_on_error=False)
            except Exception:  # connection lost or timed out: the write may have been applied, and the key makes asking again safe
                outcome.error = {
                    "code": "UNAVAILABLE",
                    "message": "The system did not answer.",
                    "next_step": "Tell the customer this is temporarily unavailable.",
                    "requires_specialist": False,
                    "retryable": True,
                }
            else:
                text = result.content[0].text if result.content else ""
                if not result.is_error:
                    outcome.ok, outcome.error, outcome.data = True, None, result.structured_content
                    outcome.replayed = bool((result.structured_content or {}).get("idempotent_replay"))
                    break
                outcome.error = _error(text)
            if not outcome.error["retryable"] or attempt == MAX_ATTEMPTS:
                break
            await asyncio.sleep(random.uniform(0.5, 1.0) * 0.1 * 2**attempt)
        outcome.duration_ms = round((time.perf_counter() - started) * 1000, 1)
        _emit({"type": "tool.finished", "server": server, "actor": principal.actor, **asdict(outcome)})
        return outcome


def _emit(event: dict) -> None:
    if sink := tool_sink.get():
        sink(event)


def _error(text: str) -> dict:
    try:
        return json.loads(text)
    except ValueError:  # not one of ours: a validation error, an unknown tool or a masked failure
        return {
            "code": "INVALID_CALL",
            "message": text[:300],
            "next_step": "Correct the arguments.",
            "requires_specialist": False,
            "retryable": False,
        }


def _strict(schema: dict) -> dict:
    """OpenAI's strict mode wants every property required, with optional ones nullable instead of defaulted."""
    required = set(schema.get("required", []))
    properties = {}
    for name, prop in schema.get("properties", {}).items():
        prop = {k: v for k, v in prop.items() if k != "default"}
        if name not in required and not any(option.get("type") == "null" for option in prop.get("anyOf", [])):
            description = prop.pop("description", None)
            prop = {"anyOf": [prop, {"type": "null"}]} | ({"description": description} if description else {})
        properties[name] = prop
    return {"type": "object", "properties": properties, "required": list(properties), "additionalProperties": False}
