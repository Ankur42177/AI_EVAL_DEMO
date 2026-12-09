import pytest
from langchain_core.messages import AIMessage

from kev_analyst.cost import BudgetExceeded, CostTracker, estimate_usd, price_usd


def test_price_strips_provider_prefix():
    # Haiku 5.5: $0.10 in / $0.50 out per 1M tokens
    assert price_usd("anthropic:claude-haiku-5-5", 1_000_000, 0) == pytest.approx(0.10)
    assert price_usd("claude-haiku-5-5", 0, 1_000_000) == pytest.approx(0.50)


def test_unknown_model_is_an_error_not_free():
    with pytest.raises(KeyError, match="No price"):
        price_usd("anthropic:claude-imaginary-9", 10, 10)


def test_tracker_reads_usage_metadata():
    t = CostTracker(budget_usd=1.0)
    msg = AIMessage("hi", usage_metadata={"input_tokens": 2000, "output_tokens": 1000, "total_tokens": 3000})
    usd = t.add_message("anthropic:claude-sonnet-5-5", msg)
    assert usd == pytest.approx(2000 * 2 / 1e6 + 1000 * 10 / 1e6)
    assert t.summary()["input_tokens"] == 2000


def test_cached_calls_count_tokens_but_cost_nothing():
    t = CostTracker(budget_usd=1.0)
    t.add("anthropic:claude-haiku-5-5", 1000, 1000, cached=True)
    assert t.usd == 0 and t.cached_calls == 1 and t.output_tokens == 1000


def test_budget_hard_stop():
    t = CostTracker(budget_usd=0.01)
    t.add("anthropic:claude-opus-5-5", 1000, 0)  # $0.004
    with pytest.raises(BudgetExceeded, match="RUN_BUDGET_USD"):
        t.add("anthropic:claude-opus-5-5", 0, 1000)  # +$0.02


def test_missing_usage_counts_as_zero():
    t = CostTracker(budget_usd=1.0)
    assert t.add_message("anthropic:claude-haiku-5-5", AIMessage("no usage")) == 0


def test_estimate_is_positive():
    assert estimate_usd("anthropic:claude-haiku-5-5", 4000, 10) > 0


def test_model_kwargs_never_send_temperature_and_validate_effort():
    from kev_analyst.config import model_kwargs

    assert model_kwargs() == {"max_tokens": 16_000}
    assert model_kwargs("low")["output_config"] == {"effort": "low"}
    assert all("temperature" not in model_kwargs(e) for e in (None, "low", "max"))
    with pytest.raises(ValueError, match="effort"):
        model_kwargs("turbo")
