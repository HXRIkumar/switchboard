# One image for the API and both MCP servers; the command picks which.
FROM python:3.13-slim-bookworm AS build
COPY --from=ghcr.io/astral-sh/uv:0.11.19 /uv /bin/uv
WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-dev --extra loop --no-install-project
COPY src ./src
COPY data/kb data/kb
COPY data/seed data/seed
RUN uv sync --frozen --no-dev --extra loop

FROM python:3.13-slim-bookworm
# The OpenAI client trusts the system's certificates, which the slim image does not have.
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates && rm -rf /var/lib/apt/lists/*
RUN useradd --create-home app
WORKDIR /app
COPY --from=build /app /app
COPY data/evals/results data/evals/results
RUN mkdir .switchboard && chown app .switchboard
USER app
ENV PATH=/app/.venv/bin:$PATH PYTHONUNBUFFERED=1
CMD ["python", "-m", "switchboard.api", "--host", "0.0.0.0"]
