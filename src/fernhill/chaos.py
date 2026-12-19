"""Fault injection for the two REST APIs.

An agent that only ever met healthy tools has never shown that it retries safely. The APIs ask
a `Chaos` object what to do with each request: wait, answer 503 before touching anything, or
run the operation and then lose the answer. The last one is the failure that matters for
writes: the caller cannot tell whether the request was applied, so it must retry with the same
idempotency key and the system must apply it once.

Faults are set per operation (the service method name) or for `"*"`, at runtime, through
`POST /admin/chaos` or directly in tests. With a seed the sequence of failures is repeatable.
"""

from __future__ import annotations

import asyncio
import random
from collections import Counter
from dataclasses import asdict, dataclass

from fernhill.errors import Unavailable

ANY = "*"


@dataclass
class Fault:
    latency_ms: float = 0.0  # added before the operation runs
    fail_rate: float = 0.0  # probability of a 503 before the operation runs
    fail_times: int = 0  # the next N requests get a 503, then this clears itself
    lose_response_times: int = 0  # the next N requests are applied, then answered with a 503

    def __post_init__(self) -> None:
        if not 0.0 <= self.fail_rate <= 1.0:
            raise ValueError("fail_rate must be between 0 and 1")
        if self.latency_ms < 0 or self.fail_times < 0 or self.lose_response_times < 0:
            raise ValueError("latency_ms, fail_times and lose_response_times cannot be negative")


class Chaos:
    def __init__(self, seed: int | None = None) -> None:
        self._rng = random.Random(seed)
        self._faults: dict[str, Fault] = {}
        self.calls: Counter[str] = Counter()  # requests seen per operation, failed or not
        self.injected: Counter[str] = Counter()  # faults injected, by kind

    def set(self, operation: str = ANY, **fault: float) -> Fault:
        """Replace the fault for one operation, or for every operation without its own."""
        self._faults[operation] = Fault(**fault)
        return self._faults[operation]

    def clear(self, operation: str | None = None) -> None:
        if operation is None:
            self._faults.clear()
        else:
            self._faults.pop(operation, None)

    def _fault(self, operation: str) -> Fault | None:
        return self._faults.get(operation) or self._faults.get(ANY)

    async def before(self, operation: str) -> None:
        """Called before the operation runs. Nothing has been written when this raises."""
        self.calls[operation] += 1
        fault = self._fault(operation)
        if fault is None:
            return
        if fault.latency_ms:
            self.injected["latency"] += 1
            await asyncio.sleep(fault.latency_ms / 1000)
        if fault.fail_times > 0:
            fault.fail_times -= 1
        elif not (fault.fail_rate and self._rng.random() < fault.fail_rate):
            return
        self.injected["unavailable"] += 1
        raise Unavailable("Injected fault: the service is temporarily unavailable.")

    def after(self, operation: str) -> None:
        """Called once the operation has committed. Raising here loses the response, not the write."""
        fault = self._fault(operation)
        if fault is None or fault.lose_response_times <= 0:
            return
        fault.lose_response_times -= 1
        self.injected["lost_response"] += 1
        raise Unavailable("Injected fault: the request was applied but its response was lost.")

    def snapshot(self) -> dict:
        return {
            "faults": {operation: asdict(fault) for operation, fault in self._faults.items()},
            "calls": dict(self.calls),
            "injected": dict(self.injected),
        }
