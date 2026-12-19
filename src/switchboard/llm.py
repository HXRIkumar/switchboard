"""The only place that talks to a language model.

One small client over OpenAI's Responses API. Every call goes through `ModelClient.complete`, so
four things hold for every agent without any of them having to remember:

- **Spending cap.** Each call is priced from its token usage and added to a ledger on disk. Once
  the ledger reaches the budget, no request is sent.
- **Recording.** Responses are stored by a hash of the whole request. The same request is never
  paid for twice, and CI replays recorded runs with no key and no network.
- **Reporting.** Each call is handed to `call_sink` with its tokens, cost and duration.
- **Three modes.** `live`; `replay`, which answers only from recordings; and `stub`, where
  registered Python functions play the model, for tests and load tests.

Two behaviours of gpt-6-luna shape the code. Reasoning effort must be set on every call, because
the default bills hidden reasoning tokens. And a few percent of structured responses carry an
extra free-text item, so the parser takes the first text block that fits the schema.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import random
import threading
import time
from collections.abc import Callable
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from openai import AsyncOpenAI
from openai.lib._pydantic import to_strict_json_schema
from pydantic import BaseModel, ValidationError

from switchboard.config import ROOT, Settings, get_settings

# USD per million tokens, from the OpenAI model pages on 2026-12-19.
PRICES = {
    "gpt-6-luna": {"input": 0.10, "cached": 0.01, "cache_write": 0.125, "output": 0.50},
    "gpt-6.1-terra": {"input": 1.00, "cached": 0.05, "cache_write": 1.25, "output": 5.00},
}
CACHEABLE_CHARS = 4_500  # about 1,024 tokens, the shortest prefix the provider caches

Role = Literal["triage", "action", "knowledge", "compose", "review", "memory", "single", "judge", "simulator"]


class BudgetExceeded(RuntimeError):
    """The spending cap is reached. Nothing was sent."""


class ReplayMiss(RuntimeError):
    """Replay mode was asked for a response nobody recorded."""


class ModelError(RuntimeError):
    """The model could not be reached, or did not return something usable."""


@dataclass(frozen=True)
class LLMCall:
    role: str
    model: str
    input_tokens: int
    cached_tokens: int
    output_tokens: int
    cost_usd: float
    duration_ms: float
    source: Literal["live", "recorded", "stub"]


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    args: dict[str, Any]


@dataclass(frozen=True)
class Request:
    """What a stub responder sees."""

    role: str
    instructions: str
    input: list[dict]
    schema: type[BaseModel] | None
    tools: list[dict]


@dataclass
class Completion:
    text: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    parsed: Any = None
    output: list[dict] = field(default_factory=list)  # items to append to the next request's input


call_sink: ContextVar[Callable[[LLMCall], None] | None] = ContextVar("llm_call_sink", default=None)
# Part of the recording key. Evals set it to the trial number, so trials are separate samples.
sample_id: ContextVar[str] = ContextVar("llm_sample_id", default="0")


def cost_usd(model: str, *, input_tokens: int, cached_tokens: int = 0, cache_write_tokens: int = 0, output_tokens: int = 0) -> float:
    p = PRICES[model]
    fresh = input_tokens - cached_tokens - cache_write_tokens
    return (fresh * p["input"] + cached_tokens * p["cached"] + cache_write_tokens * p["cache_write"] + output_tokens * p["output"]) / 1_000_000


class Ledger:
    """Money spent, as an append-only file, so the cap holds across processes and restarts."""

    def __init__(self, path: Path, budget_usd: float) -> None:
        self.path, self.budget_usd = path, budget_usd

    def spent(self) -> float:
        if not self.path.exists():
            return 0.0
        with self.path.open() as f:
            return sum(json.loads(line)["cost_usd"] for line in f if line.strip())

    def remaining(self) -> float:
        return max(0.0, self.budget_usd - self.spent())

    def check(self) -> None:
        spent = self.spent()
        if spent >= self.budget_usd:
            raise BudgetExceeded(f"Spent ${spent:.4f} of the ${self.budget_usd:.2f} budget.")

    def add(self, call: LLMCall) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        row = {"ts": datetime.now(UTC).isoformat(timespec="seconds"), "role": call.role, "model": call.model, "cost_usd": round(call.cost_usd, 8)}
        with self.path.open("a") as f:
            f.write(json.dumps(row) + "\n")


class Recordings:
    """Recorded responses, one JSON Lines file per role."""

    def __init__(self, directory: Path) -> None:
        self.directory = directory
        self._lock = threading.Lock()
        self._loaded: dict[str, dict[str, dict]] = {}

    def _role(self, role: str) -> dict[str, dict]:
        if role not in self._loaded:
            path = self.directory / f"{role}.jsonl"
            lines = path.read_text().splitlines() if path.exists() else []
            self._loaded[role] = {row["key"]: row for row in map(json.loads, lines)}
        return self._loaded[role]

    def get(self, role: str, key: str) -> dict | None:
        with self._lock:
            return self._role(role).get(key)

    def put(self, role: str, key: str, row: dict) -> None:
        with self._lock:
            self._role(role)[key] = {"key": key, **row}
            self.directory.mkdir(parents=True, exist_ok=True)
            with (self.directory / f"{role}.jsonl").open("a") as f:
                f.write(json.dumps({"key": key, **row}, ensure_ascii=False) + "\n")


StubResponder = Callable[[Request], "BaseModel | dict | str | list[ToolCall]"]


def _api_key() -> str:
    """Read the key from the environment or `.env`. It is never stored on an object, logged or returned elsewhere."""
    key = os.environ.get("OPENAI_API_KEY", "")
    env_file = ROOT / ".env"
    if not key and env_file.exists():
        for line in env_file.read_text().splitlines():
            if line.startswith("OPENAI_API_KEY="):
                key = line.split("=", 1)[1].strip().strip("\"'")
    if not key:
        raise ModelError("OPENAI_API_KEY is not set. Use SWITCHBOARD_LLM_MODE=stub or replay to run without one.")
    return key


class ModelClient:
    def __init__(self, settings: Settings | None = None, *, stubs: dict[str, StubResponder] | None = None, transport: Any = None) -> None:
        self.settings = settings or get_settings()
        self.mode = self.settings.llm_mode
        self.ledger = Ledger(self.settings.data_dir / "spend.jsonl", self.settings.budget_usd)
        self.recordings = Recordings(self.settings.llm_cache_dir)
        self.stubs = dict(stubs or {})
        self._openai = transport  # tests pass a fake; otherwise created on the first live call

    def model_for(self, role: str) -> str:
        return self.settings.judge_model if role == "judge" else self.settings.agent_model

    async def complete(
        self,
        role: Role,
        *,
        instructions: str,
        input: list[dict],
        schema: type[BaseModel] | None = None,
        tools: list[dict] | None = None,
        max_output_tokens: int = 1200,
    ) -> Completion:
        request = Request(role, instructions, input, schema, tools or [])
        if self.mode == "stub":
            return await self._stub(request)
        payload = self._payload(request, max_output_tokens)
        # A structured response can come back unusable. One more sample fixes nearly all of them.
        for attempt in range(2):
            completion = self._parse(await self._fetch(role, payload, attempt), schema)
            if schema is None or completion.parsed is not None or completion.tool_calls:
                return completion
        raise ModelError(f"The {role} model returned nothing that fits {schema.__name__}.")

    def _payload(self, request: Request, max_output_tokens: int) -> dict:
        static = {"type": "input_text", "text": request.instructions}
        if len(request.instructions) + len(json.dumps(request.tools)) >= CACHEABLE_CHARS:
            # Cache the part that never changes. Left to itself the provider would cache up to the
            # latest message, which is different every time, and charge for the write.
            static["prompt_cache_breakpoint"] = {"mode": "explicit"}
        payload: dict[str, Any] = {
            "model": self.model_for(request.role),
            "input": [{"role": "developer", "content": [static]}, *request.input],
            "reasoning": {"effort": self.settings.reasoning_effort},
            "max_output_tokens": max_output_tokens,
            "prompt_cache_options": {"mode": "explicit"},
            "store": False,
        }
        if self.settings.reasoning_effort == "none":
            payload["temperature"] = 0
        if request.tools:
            payload |= {"tools": request.tools, "parallel_tool_calls": False}
        if request.schema:
            schema = to_strict_json_schema(request.schema)
            payload["text"] = {"format": {"type": "json_schema", "name": request.schema.__name__, "strict": True, "schema": schema}}
        return payload

    async def _fetch(self, role: str, payload: dict, attempt: int) -> list[dict]:
        identity = [payload, sample_id.get(), attempt]
        key = hashlib.sha256(json.dumps(identity, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:32]
        recorded = self.recordings.get(role, key)
        if recorded:
            self._report(LLMCall(role, payload["model"], **recorded["usage"], source="recorded"))
            return recorded["output"]
        if self.mode == "replay":
            raise ReplayMiss(f"No recorded {role} response for request {key}. Record it with SWITCHBOARD_LLM_MODE=live.")

        self.ledger.check()
        if self._openai is None:
            self._openai = AsyncOpenAI(api_key=_api_key(), timeout=self.settings.llm_timeout_s, max_retries=2)
        started = time.perf_counter()
        try:
            response = await self._openai.responses.create(**payload)
        except Exception as e:
            raise ModelError(f"{type(e).__name__} from the model provider") from e
        duration_ms = (time.perf_counter() - started) * 1000

        details = response.usage.input_tokens_details
        cached, written = details.cached_tokens or 0, getattr(details, "cache_write_tokens", 0) or 0
        usage = {
            "input_tokens": response.usage.input_tokens,
            "cached_tokens": cached,
            "output_tokens": response.usage.output_tokens,
            "cost_usd": cost_usd(
                payload["model"],
                input_tokens=response.usage.input_tokens,
                cached_tokens=cached,
                cache_write_tokens=written,
                output_tokens=response.usage.output_tokens,
            ),
            "duration_ms": round(duration_ms, 1),
        }
        call = LLMCall(role, payload["model"], **usage, source="live")
        self.ledger.add(call)
        self._report(call)
        output = [_slim(item.model_dump(exclude_none=True)) for item in response.output if item.type in {"message", "function_call"}]
        self.recordings.put(role, key, {"output": output, "usage": usage})
        return output

    @staticmethod
    def _parse(output: list[dict], schema: type[BaseModel] | None) -> Completion:
        texts = [part["text"] for item in output if item["type"] == "message" for part in item["content"] if part.get("text")]
        completion = Completion(text="\n".join(texts).strip(), output=output)
        for item in output:
            if item["type"] == "function_call":
                try:
                    args = json.loads(item["arguments"] or "{}")
                except ValueError:
                    args = {}
                completion.tool_calls.append(ToolCall(item["call_id"], item["name"], args))
        for text in texts if schema else []:
            try:
                completion.parsed = schema.model_validate_json(text)
                break
            except ValidationError:
                continue
        return completion

    async def _stub(self, request: Request) -> Completion:
        delay = float(os.environ.get("SWITCHBOARD_STUB_LATENCY_MS", 0))
        if delay:
            await asyncio.sleep(random.lognormvariate(0, 0.35) * delay / 1000)
        if request.role not in self.stubs:
            raise ModelError(f"No stub is registered for the {request.role} role.")
        answer = self.stubs[request.role](request)
        self._report(LLMCall(request.role, "stub", 0, 0, 0, 0.0, delay, "stub"))
        if isinstance(answer, list):
            output = [{"type": "function_call", "call_id": c.id, "name": c.name, "arguments": json.dumps(c.args)} for c in answer]
            return Completion(tool_calls=answer, output=output)
        if request.schema:
            parsed = answer if isinstance(answer, BaseModel) else request.schema.model_validate(answer)
            return Completion(text=parsed.model_dump_json(), parsed=parsed)
        return Completion(
            text=str(answer), output=[{"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": str(answer)}]}]
        )

    @staticmethod
    def _report(call: LLMCall) -> None:
        if sink := call_sink.get():
            sink(call)


def _slim(item: dict) -> dict:
    """Keep what a later request needs: ids and provider metadata change on every call and would break replay."""
    if item["type"] == "function_call":
        return {k: item[k] for k in ("type", "call_id", "name", "arguments")}
    parts = [{"type": "output_text", "text": p["text"]} for p in item["content"] if p.get("text")]
    return {"type": "message", "role": "assistant", "content": parts}
