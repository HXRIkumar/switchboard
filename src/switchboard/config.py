"""Settings, read once from the environment (prefix SWITCHBOARD_) and from `.env`.

The OpenAI key is deliberately not a field here. Only the LLM layer reads it, straight from
the environment, so it cannot end up in a settings dump, a log line or a trace.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="SWITCHBOARD_", env_file=ROOT / ".env", extra="ignore")

    # Models. `stub` needs no key and no network; `replay` answers only from recorded responses.
    llm_mode: Literal["stub", "replay", "live"] = "stub"
    agent_model: str = "gpt-6-luna"
    judge_model: str = "gpt-6.1-terra"
    reasoning_effort: str = "none"
    budget_usd: float = 4.0  # hard stop: no model call is made once this much has been spent
    llm_timeout_s: float = 30.0

    # Storage.
    data_dir: Path = ROOT / ".switchboard"  # SQLite stores, spend ledger, downloaded models
    llm_cache_dir: Path = ROOT / "data" / "llm_cache"  # recorded model responses, committed for replay

    # Where the two MCP servers are. None means: run them in this process.
    commerce_mcp_url: str | None = None
    helpdesk_mcp_url: str | None = None
    mcp_jwt_secret: str = "dev-only-secret-change-me-0123456789abcdef"

    # Agent limits.
    max_revisions: int = 2
    max_action_steps: int = 6
    max_writes_per_run: int = 2
    retrieval_k: int = 8

    # Requests that start work, per client address.
    rate_per_minute: float = 120

    tracing_enabled: bool = False


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    return settings
