"""Token and dollar accounting for every run, with a hard budget stop.

PRICES: USD per 1M tokens (input, output), Anthropic first-party API.
Source: Claude API reference bundled with Claude Code ("Current Models", cached 2026-11-03),
read 2026-12-10. Re-check https://platform.claude.com/docs/en/about-claude/pricing before
trusting a dollar figure in an interview: prices change, and token counts do not.
Haiku 5.5 is $0.10/$0.50 only for prompts up to 100K tokens; our prompts are far below that.
"""

from __future__ import annotations

from dataclasses import dataclass, field

PRICES_PER_MTOK: dict[str, tuple[float, float]] = {
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-opus-5-5": (4.00, 20.00),
    "claude-fable-5-2": (8.00, 40.00),
}


class BudgetExceeded(RuntimeError):
    """Raised when a run's spend passes its budget. The run stops; partial results are kept."""


def _model_id(model: str) -> str:
    """'anthropic:claude-haiku-5-5' -> 'claude-haiku-5-5'."""
    return model.split(":", 1)[-1]


LOCAL_PROVIDERS = ("ollama",)  # models running on this machine: $0 per token


def price_usd(model: str, input_tokens: int, output_tokens: int) -> float:
    # Local models cost $0 per token. Tokens are still counted, so reports stay comparable
    # with Claude runs (the real local cost is time and electricity, not dollars).
    if model.partition(":")[0] in LOCAL_PROVIDERS:
        return 0.0
    try:
        inp, out = PRICES_PER_MTOK[_model_id(model)]
    except KeyError:
        raise KeyError(
            f"No price for {model!r}. Add it to PRICES_PER_MTOK in cost.py "
            "(an unknown price must not silently count as $0)."
        ) from None
    return (input_tokens * inp + output_tokens * out) / 1_000_000


@dataclass
class CostTracker:
    """Accumulates usage across all model calls in one run.

    Call add_message() on every AIMessage the model produced. Cached responses are recorded
    with cached=True: they cost nothing now, but we still count their tokens so reports
    show what the run *would* cost uncached.
    """

    budget_usd: float
    input_tokens: int = 0
    output_tokens: int = 0
    usd: float = 0.0
    calls: int = 0
    cached_calls: int = 0
    log: list[dict] = field(default_factory=list)

    def add(self, model: str, input_tokens: int, output_tokens: int, cached: bool = False) -> float:
        cost = 0.0 if cached else price_usd(model, input_tokens, output_tokens)
        self.input_tokens += input_tokens
        self.output_tokens += output_tokens
        self.usd += cost
        self.calls += 1
        self.cached_calls += int(cached)
        self.log.append(
            {"model": model, "in": input_tokens, "out": output_tokens, "usd": cost, "cached": cached}
        )
        if self.usd > self.budget_usd:
            raise BudgetExceeded(
                f"Run spent ${self.usd:.4f}, over the ${self.budget_usd:.2f} budget "
                "(RUN_BUDGET_USD). Stopping. Lower --limit or raise the budget deliberately."
            )
        return cost

    def add_message(self, model: str, message, cached: bool = False) -> float:
        """Record an AIMessage using its usage_metadata (missing metadata counts as 0 tokens)."""
        usage = getattr(message, "usage_metadata", None) or {}
        return self.add(model, usage.get("input_tokens", 0), usage.get("output_tokens", 0), cached)

    def summary(self) -> dict:
        return {
            "calls": self.calls,
            "cached_calls": self.cached_calls,
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "usd": round(self.usd, 6),
            "budget_usd": self.budget_usd,
        }


def estimate_usd(model: str, prompt_chars: int, n_calls: int, out_tokens_per_call: int = 400) -> float:
    """Rough pre-run estimate for --dry-run: ~4 characters per token for English text."""
    return n_calls * price_usd(model, prompt_chars // 4 // max(n_calls, 1), out_tokens_per_call)
