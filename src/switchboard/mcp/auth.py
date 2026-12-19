"""Short-lived tokens that say who a tool call is for.

A token names one server, the customer the conversation belongs to, and the scopes of whoever is
calling. The assistant's token has no refund or decision scope, and a server does not even list a
tool the token has no scope for.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Literal

import jwt
from fastmcp.server.auth.providers.jwt import JWTVerifier
from fastmcp.server.dependencies import get_access_token

ISSUER = "switchboard"
LIFETIME_S = 120
Actor = Literal["assistant", "specialist"]
Server = Literal["commerce", "helpdesk"]

SCOPES: dict[Actor, dict[Server, str]] = {
    "assistant": {"commerce": "commerce:read commerce:write", "helpdesk": "helpdesk:read helpdesk:write"},
    "specialist": {"commerce": "commerce:read commerce:write commerce:refund", "helpdesk": "helpdesk:read helpdesk:decide"},
}


@dataclass(frozen=True)
class Principal:
    """Who a call is made for (`email`, `ticket_id`) and by (`actor`, and `approver` when a person decided)."""

    email: str
    conversation_id: str
    turn: int = 1
    ticket_id: str | None = None
    actor: Actor = "assistant"
    approver: str | None = None


def mint(principal: Principal, server: Server, secret: str) -> str:
    if principal.actor == "specialist" and not principal.approver:
        raise ValueError("a specialist token must name the person who decided")
    claims = {
        "iss": ISSUER,
        "aud": server,
        "sub": principal.approver or "assistant",
        "actor": principal.actor,
        "email": principal.email,
        "conversation": principal.conversation_id,
        "ticket": principal.ticket_id,
        "scope": SCOPES[principal.actor][server],
        "exp": int(time.time()) + LIFETIME_S,
    }
    return jwt.encode(claims, secret, algorithm="HS256")


def verifier(server: Server, secret: str) -> JWTVerifier:
    return JWTVerifier(public_key=secret, algorithm="HS256", issuer=ISSUER, audience=server)


def claims() -> dict:
    """The verified claims of the current call. The server refuses calls without a valid token before this runs."""
    token = get_access_token()
    if token is None:
        raise RuntimeError("tool called without a token")
    return token.claims
