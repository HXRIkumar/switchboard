"""Counts what every model call of a benchmark run costs, and stops at the cap.

τ²-bench calls models in three places: the agent, the simulated customer and its own grader. They
share one function, so wrapping it catches all of them. Costs go to an append-only file, which lets
the cap hold across processes and restarts.
"""

from __future__ import annotations

import fcntl
import json
import threading
import time
from collections import deque
from collections.abc import Callable
from pathlib import Path
from random import uniform
from typing import Any

from litellm.exceptions import RateLimitError

# USD per million tokens: fresh input, cached input, output.
PRICES = {
    "gpt-6-luna": (0.10, 0.01, 0.50),
    "gpt-6.1-terra": (1.00, 0.05, 5.00),
    # The benchmark's own graders. GPT-5.5 judges whether a required fact was told, on a handful of tasks.
    "gpt-5.4-mini": (0.75, 0.075, 4.50),
    "gpt-5.5": (5.00, 0.50, 30.00),
}


TOKENS_PER_MINUTE = 1_600_000  # the account allows 2 million; requests in flight are not in the ledger yet
RATE_LIMIT_TRIES = 10


class BudgetExceeded(RuntimeError):
    """The cap is reached. Nothing was sent."""


def price(model: str, usage: Any) -> tuple[str, float]:
    name = model.split("/")[-1]
    known = next((m for m in PRICES if name.startswith(m)), None)
    if known is None:
        raise ValueError(f"no price for {model}: add it before spending money on it")
    fresh_rate, cached_rate, output_rate = PRICES[known]
    details = getattr(usage, "prompt_tokens_details", None)
    cached = getattr(details, "cached_tokens", None) or 0
    fresh = usage.prompt_tokens - cached
    return known, (fresh * fresh_rate + cached * cached_rate + usage.completion_tokens * output_rate) / 1e6


class Meter:
    def __init__(self, ledger: Path, cap_usd: float, run: str) -> None:
        self.ledger, self.cap_usd, self.run = ledger, cap_usd, run
        self._lock = threading.Lock()
        self._offset, self._spent = 0, 0.0
        self._recent: deque[tuple[float, int]] = deque()  # time and tokens of the calls of the last minute

    def spent(self) -> float:
        """Total so far, reading only the lines added since the last look."""
        with self._lock:
            if self.ledger.exists():
                with self.ledger.open() as f:
                    f.seek(self._offset)
                    while (line := f.readline()).endswith("\n"):
                        row = json.loads(line)
                        self._spent += row["usd"]
                        self._recent.append((row["t"], row.get("tokens", 0)))
                        self._offset = f.tell()
            return self._spent

    def wait_for_room(self) -> None:
        """Hold back while the last minute, over all processes, is close to the provider's limit."""
        while True:
            self.spent()
            with self._lock:
                while self._recent and self._recent[0][0] < time.time() - 60:
                    self._recent.popleft()
                if sum(tokens for _, tokens in self._recent) < TOKENS_PER_MINUTE:
                    return
            time.sleep(uniform(0.5, 2))

    def wrap(self, completion: Callable[..., Any]) -> Callable[..., Any]:
        def metered(*args: Any, **kwargs: Any) -> Any:
            if (spent := self.spent()) >= self.cap_usd:
                raise BudgetExceeded(f"${spent:.2f} of ${self.cap_usd:.2f} spent")
            if kwargs.get("api_base"):  # a model served by us costs GPU time, not tokens
                return completion(*args, **kwargs)
            price(kwargs["model"], _Zero)
            response = self._patiently(lambda: completion(*args, **kwargs))
            model, usd = price(kwargs["model"], response.usage)
            tokens = response.usage.prompt_tokens + response.usage.completion_tokens
            row = {"t": round(time.time()), "run": self.run, "model": model, "usd": round(usd, 8), "tokens": tokens}
            with self._lock, self.ledger.open("a") as f:
                fcntl.flock(f, fcntl.LOCK_EX)
                f.write(json.dumps(row) + "\n")
            return response

        return metered

    def _patiently(self, call: Callable[[], Any]) -> Any:
        for attempt in range(RATE_LIMIT_TRIES):
            self.wait_for_room()
            try:
                return call()
            except RateLimitError:
                if attempt == RATE_LIMIT_TRIES - 1:
                    raise
                time.sleep(uniform(0.5, 1) * min(20, 2**attempt))


class _Zero:
    prompt_tokens = completion_tokens = 0
