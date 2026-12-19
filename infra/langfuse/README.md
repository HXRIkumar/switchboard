# Tracing with Langfuse (optional)

The trace view in the web app needs none of this. Langfuse adds search across runs, cost over time
and a place for scores.

1. Run any Langfuse v4 or later. Their [self-hosting guide](https://langfuse.com/self-hosting/docker-compose)
   has the current Compose file: `git clone https://github.com/langfuse/langfuse && cd langfuse && docker compose up`.
2. Create a project there and copy its keys into `.env`:

```
SWITCHBOARD_TRACING_ENABLED=true
LANGFUSE_HOST=http://localhost:3000
LANGFUSE_PUBLIC_KEY=pk-lf-...
LANGFUSE_SECRET_KEY=sk-lf-...
```

Each message becomes one trace: a span for every step, and under it the model calls with their tokens
and cost and the tool calls. `uv run python scripts/check_langfuse.py` checks your setup end to end,
and CI does the same against a fresh Langfuse. Traces are grouped by conversation. Customers appear as a hash,
never an email address, and card numbers are removed before anything is sent
(`src/switchboard/observability.py`).
