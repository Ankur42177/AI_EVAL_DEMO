"""End-to-end run scripts with a scripted fake model: no network, no key, no money.

Guards: the real ChatAnthropic is patched to explode, so a wiring mistake can never send a
request. RUNS_DIR and CACHE_DIR point at tmp_path so the real cache is never touched (a fake
answer in the real cache would silently poison the first real run).
"""

import json
import runpy
import sys
from pathlib import Path

import pytest
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage

from kev_analyst import agent_v1, cache, config, runner

ROOT = Path(__file__).resolve().parents[1]
USAGE = {"input_tokens": 50, "output_tokens": 20, "total_tokens": 70}


class Fake(GenericFakeChatModel):
    def bind_tools(self, tools, **kwargs):
        return self


@pytest.fixture
def sandbox(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "RUNS_DIR", tmp_path / "runs")
    monkeypatch.setattr(cache, "CACHE_DIR", tmp_path / "cache")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "offline-test-not-a-real-key")
    # Pin the model: a user's .env may say AGENT_MODEL=ollama:..., which would change prices
    # (local = $0) and the credential check. These tests are about the Claude path.
    monkeypatch.setenv("AGENT_MODEL", "anthropic:claude-haiku-5-5")
    monkeypatch.setenv("JUDGE_MODEL", "anthropic:claude-sonnet-5-5")
    from langchain_anthropic import ChatAnthropic
    from langchain_ollama import ChatOllama

    def no_network(*a, **k):
        raise AssertionError("a real model call was attempted in an offline test")

    monkeypatch.setattr(ChatAnthropic, "_generate", no_network)
    monkeypatch.setattr(ChatOllama, "_generate", no_network)
    for phase in ("phase1", "phase2"):
        (tmp_path / "runs" / phase).mkdir(parents=True)
        (tmp_path / "runs" / phase / "PREDICTIONS.md").write_text("my prediction")
    return tmp_path


def run_script(name: str, argv: list[str], monkeypatch) -> int:
    monkeypatch.setattr(sys, "argv", [name, *argv])
    module = runpy.run_path(str(ROOT / "scripts" / name), run_name="under_test")
    return module["main"]()


def summaries(root: Path, phase: str) -> list[dict]:
    return [json.loads(p.read_text()) for p in sorted((root / "runs" / phase).glob("*.summary.json"))]


def test_phase1_second_run_is_free(sandbox, monkeypatch):
    def fake_model(name=None, **kw):
        return Fake(messages=iter([AIMessage("I think it was 2023-01-01.", usage_metadata=USAGE)] * 10))

    monkeypatch.setattr(config, "make_model", fake_model)  # patched BEFORE the script imports it
    assert run_script("run_phase1.py", ["--limit", "2"], monkeypatch) == 0
    assert run_script("run_phase1.py", ["--limit", "2"], monkeypatch) == 0
    first, second = summaries(sandbox, "phase1")
    assert (first["cached_calls"], first["usd"] > 0) == (0, True)
    assert (second["cached_calls"], second["usd"]) == (2, 0)
    rows = [json.loads(x) for x in next((sandbox / "runs" / "phase1").glob("*Z.jsonl")).read_text().splitlines()]
    assert rows[0]["expected_text"] == "Palo Alto Networks / PAN-OS"


def test_phase2_records_full_trajectory(sandbox, monkeypatch):
    seq = [
        AIMessage("", tool_calls=[{"name": "get_cve", "args": {"cve_id": "CVE-2024-3400"}, "id": "c1"}],
                  usage_metadata=USAGE),
        AIMessage("Palo Alto Networks PAN-OS.", usage_metadata=USAGE),
    ]
    monkeypatch.setattr(agent_v1, "make_model", lambda name=None, **kw: Fake(messages=iter(seq)))
    assert run_script("run_phase2.py", ["--limit", "1"], monkeypatch) == 0
    rec = json.loads(next((sandbox / "runs" / "phase2").glob("*Z.jsonl")).read_text().splitlines()[0])
    assert rec["tool_calls"][0]["name"] == "get_cve"
    assert '"FOUND"' in rec["tool_calls"][0]["output"]
    assert rec["answer"] == "Palo Alto Networks PAN-OS."
    assert summaries(sandbox, "phase2")[0]["calls"] == 2


def test_budget_stop_keeps_partial_results(sandbox, monkeypatch):
    big = {"input_tokens": 10_000_000, "output_tokens": 0, "total_tokens": 10_000_000}  # $1 on Haiku
    monkeypatch.setattr(config, "make_model",
                        lambda name=None, **kw: Fake(messages=iter([AIMessage("x", usage_metadata=big)] * 5)))
    assert run_script("run_phase1.py", ["--limit", "3", "--budget", "0.5"], monkeypatch) == 3
    assert "stopped" in summaries(sandbox, "phase1")[0]
