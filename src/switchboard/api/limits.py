"""A per-client token bucket in front of the endpoints that start work.

Every POST starts a run, and a run costs model tokens, so an unthrottled client can spend the
whole budget in seconds. The limit is in-process on purpose: one API process serves the demo,
and a shared store would be a dependency with nothing to share. Behind a load balancer this
belongs at the edge instead.
"""

from __future__ import annotations

import json
import math
import time
from collections.abc import Callable

from starlette.types import ASGIApp, Receive, Scope, Send

MAX_TRACKED_CLIENTS = 10_000


class TokenBucket:
    """`burst` requests at once, refilled at `per_minute`. One bucket per client address."""

    def __init__(self, burst: int, per_minute: float, *, clock: Callable[[], float] = time.monotonic) -> None:
        if burst < 1 or per_minute <= 0:
            raise ValueError("burst must be at least 1 and per_minute positive")
        self.burst = burst
        self.rate = per_minute / 60.0
        self.clock = clock
        self._buckets: dict[str, tuple[float, float]] = {}  # client -> (tokens, last refill time)

    def take(self, client: str) -> float:
        """Take one token. Returns 0.0 when allowed, else the seconds until a token is available."""
        now = self.clock()
        tokens, last = self._buckets.get(client, (float(self.burst), now))
        tokens = min(float(self.burst), tokens + (now - last) * self.rate)
        if len(self._buckets) >= MAX_TRACKED_CLIENTS and client not in self._buckets:
            self._forget_idle(now)
        if tokens < 1.0:
            self._buckets[client] = (tokens, now)
            return (1.0 - tokens) / self.rate
        self._buckets[client] = (tokens - 1.0, now)
        return 0.0

    def _forget_idle(self, now: float) -> None:
        """Drop clients whose bucket has refilled: forgetting them changes nothing they can observe.

        Without this an attacker cycling source addresses grows the table without bound.
        """
        full_after = self.burst / self.rate
        self._buckets = {client: state for client, state in self._buckets.items() if now - state[1] < full_after}


class RateLimitMiddleware:
    """Answers 429 with `Retry-After` when a client's bucket is empty. Only POST is limited.

    Pure ASGI rather than `BaseHTTPMiddleware`, so it never sits between the event stream and
    the socket. The client is the peer address: `X-Forwarded-For` is not trusted because any
    caller can set it.
    """

    def __init__(self, app: ASGIApp, bucket: TokenBucket) -> None:
        self.app = app
        self.bucket = bucket

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] != "POST":
            await self.app(scope, receive, send)
            return
        client = scope.get("client")
        wait = self.bucket.take(client[0] if client else "unknown")
        if wait == 0.0:
            await self.app(scope, receive, send)
            return
        retry_after = max(1, math.ceil(wait))
        body = json.dumps({"error": {"code": "rate_limited", "message": f"Too many requests. Try again in {retry_after} seconds."}}).encode()
        headers = [
            (b"content-type", b"application/json"),
            (b"content-length", str(len(body)).encode()),
            (b"retry-after", str(retry_after).encode()),
        ]
        await send({"type": "http.response.start", "status": 429, "headers": headers})
        await send({"type": "http.response.body", "body": body})
