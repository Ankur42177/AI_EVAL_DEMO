"""Settings read from environment variables (and AI_AGENT/.env if present).

Models are "provider:model" strings for init_chat_model, so swapping provider is a config
change, not a code change. See .env.example.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

from dotenv import load_dotenv

from kev_analyst.db import PROJECT_ROOT

load_dotenv(PROJECT_ROOT / ".env")


@dataclass(frozen=True)
class Settings:
    agent_model: str
    judge_model: str
    run_budget_usd: float
    langsmith_tracing: bool


def get_settings() -> Settings:
    return Settings(
        agent_model=os.getenv("AGENT_MODEL", "anthropic:claude-haiku-5-5"),
        judge_model=os.getenv("JUDGE_MODEL", "anthropic:claude-sonnet-5-5"),
        run_budget_usd=float(os.getenv("RUN_BUDGET_USD", "1.00")),
        langsmith_tracing=os.getenv("LANGSMITH_TRACING", "false").lower() == "true",
    )


EFFORT_LEVELS = ("low", "medium", "high", "xhigh", "max")
MAX_TOKENS = 16_000  # non-streaming default recommended for Claude; KEV answers are short


def model_kwargs(effort: str | None = None) -> dict:
    """The exact extra settings we send with every request. The cache key uses this dict too,
    so a run with different settings can never be served a cached answer from another config.

    Not sent, on purpose:
      - temperature / top_p / top_k: current Claude models return HTTP 400 for non-default
        values (API version 2026-10-21). Variance is measured with k trials instead.
      - forced tool_choice ("any" / a named tool): rejected with HTTP 400 by Claude Opus 5.5,
        Sonnet 5.5 and Fable 5.1/5.2. We rely on the default "auto" plus good tool docstrings.
    """
    kwargs: dict = {"max_tokens": MAX_TOKENS}
    if effort is not None:
        if effort not in EFFORT_LEVELS:
            raise ValueError(f"effort must be one of {EFFORT_LEVELS}, got {effort!r}")
        kwargs["output_config"] = {"effort": effort}  # Claude's thinking-depth / spend control
    return kwargs


def make_model(model: str | None = None, effort: str | None = None):
    """Create a chat model with init_chat_model, sending only model_kwargs(effort)."""
    from langchain.chat_models import init_chat_model

    return init_chat_model(model or get_settings().agent_model, **model_kwargs(effort))


def require_credentials() -> None:
    """Fail fast with a helpful message instead of a stack trace from deep inside a run."""
    if not os.getenv("ANTHROPIC_API_KEY"):
        raise SystemExit(
            "ANTHROPIC_API_KEY is not set. Copy .env.example to .env and add your key "
            "(or export it in your shell). Use --dry-run to preview a run without a key."
        )
