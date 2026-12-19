"""Prove that tracing works: run one recorded conversation, then read its trace back from Langfuse.

    SWITCHBOARD_TRACING_ENABLED=true LANGFUSE_HOST=... LANGFUSE_PUBLIC_KEY=... LANGFUSE_SECRET_KEY=... \\
        uv run python scripts/check_langfuse.py

Uses recorded model answers, so it needs no OpenAI key.
"""

import asyncio
import os
import tempfile
import time
from pathlib import Path

os.environ["SWITCHBOARD_LLM_MODE"] = "replay"

from switchboard import observability
from switchboard.evals.dataset import load_cases
from switchboard.runtime import RunRecord, Runtime


async def converse() -> tuple[RunRecord, str]:
    case = next(c for c in load_cases() if c.id == "esc-01")
    runtime = await Runtime.create(data_dir=Path(tempfile.mkdtemp()))
    record = await runtime.run_turn(case.email, case.say[0])
    await runtime.settle()
    await runtime.close()
    return record, case.email


record, email = asyncio.run(converse())
assert record.error is None, record.error
client = observability._client()
assert client, "tracing is not enabled"

expected = 1 + len({c["role"] for c in record.llm_calls}) + len(record.llm_calls) + len(record.tool_calls)
deadline = time.time() + 120
while True:
    pages = client.iter_observation_pages(trace_id=observability.trace_id(record.run_id), fields="core,basic,io,model,usage")
    seen = [o for page in pages for o in page.data]
    if len(seen) >= expected or time.time() > deadline:
        break
    time.sleep(2)

kinds = [str(getattr(o.type, "value", o.type)).upper() for o in seen]
calls = [o for o, kind in zip(seen, kinds, strict=True) if kind == "GENERATION"]
tools = [o for o, kind in zip(seen, kinds, strict=True) if kind == "TOOL"]
cost = sum(o.total_cost or 0 for o in calls)
print(f"{len(seen)} observations, {len(calls)} model calls, {len(tools)} tool calls, ${cost:.6f}")

assert len(calls) == len(record.llm_calls), f"expected {len(record.llm_calls)} model calls"
assert len(tools) == len(record.tool_calls), f"expected {len(record.tool_calls)} tool calls"
assert abs(cost - record.cost_usd) < 1e-5, f"expected a cost of ${record.cost_usd}"
assert {o.session_id for o in seen} == {record.conversation_id}
assert {o.user_id for o in seen} == {observability.customer_ref(email)}
ids = {o.id for o in seen}
assert sum(o.parent_observation_id not in ids for o in seen) == 1, "the steps are not joined into one trace"
print("Langfuse has the whole conversation, with the right cost, and the customer only as a hash.")
