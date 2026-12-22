"""Free local mode (Ollama): provider parsing, settings sent, $0 cost, credential checks.

Everything here is offline except test_live_local_tool_call, which is marked `local` and
skips itself unless an Ollama server answers and the model is pulled.
"""

import json
import os
import urllib.request

import pytest
from langchain_core.messages import ToolMessage

from kev_analyst import config
from kev_analyst.cache import cache_key
from kev_analyst.config import is_local, model_kwargs, provider_of
from kev_analyst.cost import CostTracker, price_usd

LOCAL_TEST_MODEL = os.getenv("LOCAL_TEST_MODEL", "ollama:qwen3:1.7b")  # laptop profile, 1.5 GB


@pytest.mark.parametrize(
    "model, provider",
    [
        ("ollama:qwen3:8b", "ollama"),            # the tag's own colon is not a provider split
        ("ollama:llama3.1:8b", "ollama"),
        ("anthropic:claude-haiku-5-5", "anthropic"),
        ("claude-sonnet-5-5", "anthropic"),       # bare Claude name, as init_chat_model infers
    ],
)
def test_provider_of(model, provider):
    assert provider_of(model) == provider


def test_provider_of_rejects_unknown():
    with pytest.raises(ValueError, match="provider:model"):
        provider_of("qwen3:8b")  # 'qwen3' is not a provider: ambiguous, so refuse


def test_is_local():
    assert is_local("ollama:qwen3:1.7b")
    assert not is_local("anthropic:claude-haiku-5-5")


def test_local_cost_is_zero_but_tokens_are_counted():
    assert price_usd("ollama:qwen3:8b", 1_000_000, 1_000_000) == 0.0
    t = CostTracker(budget_usd=0.0)  # a $0 budget never trips on local models
    t.add("ollama:qwen3:8b", 1200, 300)
    assert (t.usd, t.input_tokens, t.output_tokens) == (0.0, 1200, 300)


def test_unknown_claude_price_still_raises():
    with pytest.raises(KeyError):
        price_usd("anthropic:claude-imaginary-9", 10, 10)


def test_model_kwargs_local(monkeypatch):
    monkeypatch.setenv("OLLAMA_REASONING", "off")
    kw = model_kwargs(model="ollama:qwen3:8b")
    assert kw == {"num_predict": config.OLLAMA_MAX_TOKENS, "num_ctx": config.OLLAMA_NUM_CTX,
                  "keep_alive": config.OLLAMA_KEEP_ALIVE, "reasoning": False}
    assert model_kwargs(model="ollama:qwen3:8b", temperature=0.0)["temperature"] == 0.0
    monkeypatch.setenv("OLLAMA_REASONING", "on")
    assert model_kwargs(model="ollama:qwen3:8b")["reasoning"] is True


def test_reasoning_auto_follows_model_capability(monkeypatch):
    """auto: thinking-capable models get reasoning=True so scratch work never reaches the
    answer text (measured: qwen3 with reasoning=False still thinks, inline)."""
    monkeypatch.setenv("OLLAMA_REASONING", "auto")
    caps = {"qwen3:8b": frozenset({"tools", "thinking"}), "llama3.1:8b": frozenset({"tools"})}
    monkeypatch.setattr(config, "ollama_capabilities", lambda tag: caps.get(tag, frozenset()))
    assert config.ollama_reasoning("ollama:qwen3:8b") is True
    assert config.ollama_reasoning("ollama:llama3.1:8b") is False
    assert config.ollama_reasoning("ollama:unknown:1b") is False  # server down / not pulled


def test_model_kwargs_refuses_mismatched_settings():
    with pytest.raises(ValueError, match="Claude-only"):
        model_kwargs("low", model="ollama:qwen3:8b")
    with pytest.raises(ValueError, match="temperature"):
        model_kwargs(model="anthropic:claude-haiku-5-5", temperature=0.0)
    # default (model=None) is the original Claude behaviour, unchanged
    assert model_kwargs() == {"max_tokens": config.MAX_TOKENS}


def test_cache_key_differs_by_provider():
    msgs = [{"role": "human", "content": "hi"}]
    assert cache_key("ollama:qwen3:8b", msgs) != cache_key("ollama:qwen3:1.7b", msgs)
    assert cache_key("ollama:qwen3:8b", msgs) != cache_key("anthropic:claude-haiku-5-5", msgs)


def test_make_model_local_builds_chat_ollama_without_network(monkeypatch):
    monkeypatch.setenv("OLLAMA_REASONING", "off")
    from langchain_ollama import ChatOllama

    m = config.make_model("ollama:qwen3:8b", temperature=0.2)
    assert isinstance(m, ChatOllama)
    assert (m.model, m.num_predict, m.reasoning, m.temperature) == ("qwen3:8b", config.OLLAMA_MAX_TOKENS, False, 0.2)


def test_require_credentials_local_needs_server_not_key(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr(config, "ollama_up", lambda *a, **k: True)
    config.require_credentials("ollama:qwen3:8b")  # no key needed: no exception
    monkeypatch.setattr(config, "ollama_up", lambda *a, **k: False)
    with pytest.raises(SystemExit, match="ollama serve"):
        config.require_credentials("ollama:qwen3:8b")


def test_require_credentials_claude_without_key_points_to_local_mode(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    with pytest.raises(SystemExit, match="ollama:qwen3:8b"):
        config.require_credentials("anthropic:claude-haiku-5-5")


def _model_pulled(model: str) -> bool:
    try:
        with urllib.request.urlopen("http://127.0.0.1:11434/api/tags", timeout=2) as r:
            names = {m["name"] for m in json.load(r)["models"]}
    except OSError:
        return False
    return model.split(":", 1)[1] in names


@pytest.mark.local
@pytest.mark.skipif(not config.ollama_up(), reason="no Ollama server on 127.0.0.1:11434")
def test_live_local_tool_call():
    """Real local model, real tools: the agent must look the CVE up instead of answering
    from memory. Slow (seconds) and free. Skips when the server is down or the model absent."""
    if not _model_pulled(LOCAL_TEST_MODEL):
        pytest.skip(f"{LOCAL_TEST_MODEL} not pulled (ollama pull {LOCAL_TEST_MODEL.split(':', 1)[1]})")
    from kev_analyst.agent_v1 import ask, build_agent

    agent = build_agent(LOCAL_TEST_MODEL, temperature=0.0)
    msgs = ask(agent, "Use the get_cve tool to look up CVE-2021-44228 and tell me its vendor.")
    tool_outputs = [m.content for m in msgs if isinstance(m, ToolMessage)]
    assert any('"FOUND"' in out and "Apache" in out for out in tool_outputs), msgs


def test_default_profile_is_fast_and_small(monkeypatch):
    """Laptop profile: thinking off, short outputs, 4K context (1.5 GB, ~1.5 s on qwen3:1.7b)."""
    monkeypatch.delenv("OLLAMA_REASONING", raising=False)
    kw = model_kwargs(model="ollama:qwen3:1.7b")
    assert kw["reasoning"] is False
    assert kw["num_predict"] <= 512
    assert kw["num_ctx"] == config.OLLAMA_NUM_CTX
