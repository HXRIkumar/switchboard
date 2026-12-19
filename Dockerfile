# syntax=docker/dockerfile:1
#
# One image for every Python service. The command selects the service:
#
#   API (default)   uvicorn switchboard.api:create_app --factory --host 0.0.0.0 --port 8000
#   commerce REST   uvicorn fernhill.commerce.api:create_app --factory --host 0.0.0.0 --port 8101
#   helpdesk REST   uvicorn fernhill.helpdesk.api:create_app --factory --host 0.0.0.0 --port 8102
#   commerce MCP    python -m switchboard.mcp_servers commerce
#   helpdesk MCP    python -m switchboard.mcp_servers helpdesk

FROM python:3.13-slim-bookworm AS builder

COPY --from=ghcr.io/astral-sh/uv:0.11.19 /uv /bin/uv

# Copy mode because the cache mount is a different filesystem; no interpreter downloads so the
# virtual environment points at the same /usr/local Python the runtime stage has.
ENV UV_LINK_MODE=copy \
    UV_COMPILE_BYTECODE=1 \
    UV_PYTHON_DOWNLOADS=never

WORKDIR /app

# Dependencies first, from the lockfile alone, so this layer is rebuilt only when it changes.
RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=uv.lock,target=uv.lock \
    --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    uv sync --frozen --no-dev --no-install-project

# The project is installed editable on purpose: the code locates data/ relative to the source
# tree (parents of src/switchboard/config.py), so /app must keep the repository layout.
COPY pyproject.toml uv.lock README.md ./
COPY src ./src
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev


FROM python:3.13-slim-bookworm AS runtime

# The OpenAI client verifies TLS against the operating system trust store, not certifi.
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --system --uid 10001 --user-group --home-dir /home/switchboard --create-home switchboard \
    && mkdir -p /data \
    && chown switchboard:switchboard /data

WORKDIR /app

COPY --from=builder /app/.venv ./.venv
COPY --from=builder /app/src ./src
# Seed data, the knowledge base and recorded model responses. Owned by the service user because
# live mode records new responses into data/llm_cache.
COPY --chown=switchboard:switchboard data ./data

ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    SWITCHBOARD_DATA_DIR=/data \
    FASTEMBED_CACHE_PATH=/data/models

USER switchboard
VOLUME ["/data"]
EXPOSE 8000 8101 8102 8201 8202

CMD ["uvicorn", "switchboard.api:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
