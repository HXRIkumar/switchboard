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
from collections.abc import Callable
from pathlib import Path
from typing import Any

# USD per million tokens: fresh input, cached input, output.
PRICES = {
    "gpt-6-luna": (0.10, 0.01, 0.50),
    "gpt-6.1-terra": (1.00, 0.05, 5.00),
    # The benchmark's own graders. GPT-5.5 judges whether a required fact was told, on a handful of tasks.
    "gpt-5.4-mini": (0.75, 0.075, 4.50),
    "gpt-5.5": (5.00, 0.50, 30.00),
}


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

    def spent(self) -> float:
        """Total so far, reading only the lines added since the last look."""
        with self._lock:
            if self.ledger.exists():
                with self.ledger.open() as f:
                    f.seek(self._offset)
                    while (line := f.readline()).endswith("\n"):
                        self._spent += json.loads(line)["usd"]
                        self._offset = f.tell()
            return self._spent

    def wrap(self, completion: Callable[..., Any]) -> Callable[..., Any]:
        def metered(*args: Any, **kwargs: Any) -> Any:
            if (spent := self.spent()) >= self.cap_usd:
                raise BudgetExceeded(f"${spent:.2f} of ${self.cap_usd:.2f} spent")
            if not kwargs.get("api_base"):  # a model served by us costs GPU time, not tokens
                price(kwargs["model"], _Zero)
            response = completion(*args, **kwargs)
            model, usd = ("self-hosted", 0.0) if kwargs.get("api_base") else price(kwargs["model"], response.usage)
            row = {"t": round(time.time()), "run": self.run, "model": model, "usd": round(usd, 8)}
            with self._lock, self.ledger.open("a") as f:
                fcntl.flock(f, fcntl.LOCK_EX)
                f.write(json.dumps(row) + "\n")
            return response

        return metered


class _Zero:
    prompt_tokens = completion_tokens = 0
