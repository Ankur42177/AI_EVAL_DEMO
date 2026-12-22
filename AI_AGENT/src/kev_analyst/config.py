"""Settings read from environment variables (and AI_AGENT/.env if present).

Models are "provider:model" strings for init_chat_model, so swapping provider is a config
change, not a code change. See .env.example.
"""

from __future__ import annotations

import functools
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
# Laptop-friendly local profile (measured 2026-12-22 on a 16 GB Mac, qwen3:1.7b through the real
# agent): 1.5 GB loaded, 1.2-1.6 s per full tool-calling answer. Thinking is what makes local
# models slow (qwen3:8b with thinking: 5.6 GB, 30-60 s), so it is off by default.
OLLAMA_MAX_TOKENS = int(os.getenv("OLLAMA_NUM_PREDICT", "256"))  # KEV answers are short
OLLAMA_NUM_CTX = int(os.getenv("OLLAMA_NUM_CTX", "4096"))  # 2048 saves 0.3 GB but can cut long tool outputs
OLLAMA_KEEP_ALIVE = os.getenv("OLLAMA_KEEP_ALIVE", "10m")  # stay loaded between questions: no reload delay
LOCAL_PROVIDERS = ("ollama",)  # run on this machine: free, no API key


def provider_of(model: str) -> str:
    """'ollama:qwen3:8b' -> 'ollama'; 'anthropic:claude-haiku-5-5' -> 'anthropic'.

    A bare 'claude-...' name is treated as anthropic (init_chat_model infers the same).
    Only the text before the FIRST colon is the provider: Ollama tags contain colons too.
    """
    head, sep, _ = model.partition(":")
    if sep and head in ("anthropic", *LOCAL_PROVIDERS):
        return head
    if model.startswith("claude"):
        return "anthropic"
    raise ValueError(
        f"Can't tell the provider of {model!r}. Write it as 'provider:model', "
        "e.g. 'anthropic:claude-haiku-5-5' or 'ollama:qwen3:8b'."
    )


def is_local(model: str) -> bool:
    return provider_of(model) in LOCAL_PROVIDERS


@functools.lru_cache(maxsize=32)
def ollama_capabilities(model_tag: str) -> frozenset[str]:
    """What Ollama says a pulled model can do, e.g. {'completion', 'tools', 'thinking'}.
    Empty if the server is unreachable (then we assume no thinking support)."""
    import json
    import urllib.request

    req = urllib.request.Request(
        os.getenv("OLLAMA_HOST", "http://127.0.0.1:11434").rstrip("/") + "/api/show",
        data=json.dumps({"model": model_tag}).encode(),
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=3) as r:
            return frozenset(json.load(r).get("capabilities") or [])
    except (OSError, ValueError):
        return frozenset()


def ollama_reasoning(model: str) -> bool:
    """Should we send reasoning=True to this local model? OLLAMA_REASONING = auto | on | off.

    Measured on this project (qwen3:4b, Ollama 0.40): with reasoning=False the model STILL
    thinks and the thinking lands, untagged, at the start of the answer ("Okay, let me
    process this..."). With the library default (None) it arrives inside <think> tags. Either
    way a grader would score scratch work as claims. reasoning=True moves the thinking to
    additional_kwargs['reasoning_content'] and leaves a clean answer, at the same speed.
    'auto' sends True whenever Ollama reports the 'thinking' capability.

    Default is 'off' (fast profile): thinking costs up to num_predict tokens per call, which is
    what made qwen3:8b take 30-60 s. Measured on qwen3:1.7b with Ollama 0.40.17, reasoning=False
    gives clean answers in about 1.5 s. Set OLLAMA_REASONING=auto to trade speed for thinking.
    """
    mode = os.getenv("OLLAMA_REASONING", "off").lower()
    if mode in ("on", "true", "1"):
        return True
    if mode in ("off", "false", "0"):
        return False
    return "thinking" in ollama_capabilities(model.partition(":")[2])


def model_kwargs(
    effort: str | None = None, model: str | None = None, temperature: float | None = None
) -> dict:
    """The exact extra settings we send with every request. The cache key uses this dict too,
    so a run with different settings can never be served a cached answer from another config.

    model=None means "a Claude model" (the original behaviour, so old callers are unchanged).

    Claude (anthropic:*). Not sent, on purpose:
      - temperature / top_p / top_k: current Claude models return HTTP 400 for non-default
        values (API version 2026-10-21). Variance is measured with k trials instead.
      - forced tool_choice ("any" / a named tool): rejected with HTTP 400 by Claude Opus 5.5,
        Sonnet 5.5 and Fable 5.1/5.2. We rely on the default "auto" plus good tool docstrings.
    Local (ollama:*): temperature IS allowed, so the Phase 5 temperature experiment runs
    locally. effort is a Claude-only setting and is refused here rather than silently ignored.
    """
    if model is not None and is_local(model):
        if effort is not None:
            raise ValueError("effort is a Claude-only setting; for local models vary --temperature")
        kwargs: dict = {
            "num_predict": OLLAMA_MAX_TOKENS,
            "num_ctx": OLLAMA_NUM_CTX,
            "keep_alive": OLLAMA_KEEP_ALIVE,
            "reasoning": ollama_reasoning(model),
        }
        if temperature is not None:
            kwargs["temperature"] = temperature
        return kwargs

    if temperature is not None:
        raise ValueError(
            "Claude models reject temperature (HTTP 400). Measure variance with --trials, "
            "or vary --effort; temperature works only with local ollama:* models."
        )
    kwargs = {"max_tokens": MAX_TOKENS}
    if effort is not None:
        if effort not in EFFORT_LEVELS:
            raise ValueError(f"effort must be one of {EFFORT_LEVELS}, got {effort!r}")
        kwargs["output_config"] = {"effort": effort}  # Claude's thinking-depth / spend control
    return kwargs


def make_model(model: str | None = None, effort: str | None = None, temperature: float | None = None):
    """Create a chat model with init_chat_model, sending only model_kwargs(...)."""
    from langchain.chat_models import init_chat_model

    name = model or get_settings().agent_model
    return init_chat_model(name, **model_kwargs(effort, model=name, temperature=temperature))


def ollama_up(base_url: str | None = None, timeout: float = 2.0) -> bool:
    """True if a local Ollama server answers. Used by require_credentials and the local tests."""
    import urllib.request

    url = (base_url or os.getenv("OLLAMA_HOST", "http://127.0.0.1:11434")).rstrip("/")
    if not url.startswith("http"):
        url = "http://" + url
    try:
        with urllib.request.urlopen(url + "/api/version", timeout=timeout) as r:
            return r.status == 200
    except OSError:
        return False


def require_credentials(model: str | None = None) -> None:
    """Fail fast with a helpful message instead of a stack trace from deep inside a run.

    Claude needs ANTHROPIC_API_KEY. A local ollama:* model needs no key, only a running server.
    """
    name = model or get_settings().agent_model
    if is_local(name):
        if not ollama_up():
            raise SystemExit(
                "The Ollama server is not running. Start it with `ollama serve` "
                "(or ./start.sh --with-ollama). See RUNNING_FREE_LOCAL.md."
            )
        return
    if not os.getenv("ANTHROPIC_API_KEY"):
        raise SystemExit(
            "ANTHROPIC_API_KEY is not set. Copy .env.example to .env and add your key "
            "(or export it in your shell). No key? Run free on a local model instead: "
            "set AGENT_MODEL=ollama:qwen3:8b (see RUNNING_FREE_LOCAL.md). "
            "Use --dry-run to preview a run without calling any model."
        )
