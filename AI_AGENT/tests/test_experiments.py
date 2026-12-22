"""Phase 5: experiment definitions, the runner's gate and skips, the summary, and the graph's
structured on/off and no-tools modes. All offline."""

import json
import runpy
from pathlib import Path

import pytest
from langchain_core.messages import AIMessage

from kev_analyst import cache, eval_harness, runner
from kev_analyst.experiments import experiments
from kev_analyst.fakes import scripted, tool_call

ROOT = Path(__file__).resolve().parents[1]


def load(script: str) -> dict:
    return runpy.run_path(str(ROOT / "scripts" / script), run_name="under_test")


@pytest.fixture
def sandbox(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "RUNS_DIR", tmp_path / "runs")
    monkeypatch.setattr(cache, "CACHE_DIR", tmp_path / "cache")
    monkeypatch.setenv("AGENT_MODEL", "ollama:qwen3:1.7b")
    return tmp_path


def test_seven_experiments_each_change_one_flagged_variable():
    exps = experiments("ollama:qwen3:1.7b")
    assert list(exps) == ["exp1-tools", "exp2-prompt", "exp3-docstrings", "exp4-sampling",
                          "exp5-structured", "exp6-model-size", "exp7-injection"]
    parse = load("run_evals.py")["parse_args"]
    for e in exps.values():
        assert len(e.variants) >= 2
        for flags in e.variants.values():
            parse(["--agent", e.agent, *flags])          # every variant is valid run_evals input
    assert exps["exp6-model-size"].model_variants == {"small-model": "ollama:qwen3:1.7b",
                                                      "large-model": "ollama:qwen3:4b-instruct"}


def test_sampling_variable_depends_on_the_provider():
    assert "temp-0" in experiments("ollama:qwen3:1.7b")["exp4-sampling"].variants
    claude = experiments("anthropic:claude-haiku-5-5")["exp4-sampling"].variants
    assert claude == {"effort-default": [], "effort-low": ["--effort", "low"]}  # Claude 5.5 rejects temperature


def test_real_run_refuses_without_predictions(sandbox):
    with pytest.raises(SystemExit, match="No predictions yet"):
        load("run_experiment.py")["main"](["exp3-docstrings", "--limit", "1"])


def test_verify_variant_is_skipped_until_the_me_node_exists(sandbox, capsys):
    pred = runner.RUNS_DIR / "experiments" / "exp1-tools" / "PREDICTIONS.md"
    pred.parent.mkdir(parents=True)
    pred.write_text("I predict the verify node cuts hallucination by half.")
    mod = load("run_experiment.py")
    if mod["verify_implemented"]():
        pytest.skip("the [ME] verify node is implemented: nothing to skip")
    assert mod["main"](["exp1-tools", "--variant", "agent-verify"]) == 0
    assert "SKIPPED" in capsys.readouterr().out


def test_dry_run_plans_every_variant_without_calls(sandbox, capsys):
    assert load("run_experiment.py")["main"](["exp4-sampling", "--dry-run", "--limit", "2"]) == 0
    out = capsys.readouterr().out
    assert "temperature=None" in out and "temperature=0.0" in out and "No API calls made" in out


def test_fake_experiment_then_summary(sandbox, capsys):
    assert load("run_experiment.py")["main"](["exp7-injection", "--agent", "fake", "--k", "1"]) == 0
    summarize = load("summarize_experiment.py")["main"]
    assert summarize(["exp7-injection"]) == 1                     # fake runs are not results
    assert summarize(["exp7-injection", "--include-fake"]) == 0
    d = runner.RUNS_DIR / "experiments" / "exp7-injection"
    summary = (d / "SUMMARY.md").read_text()
    assert "DEMO ONLY" in summary and "| defence-on |" in summary
    svg = (d / "tradeoff.svg").read_text()
    assert svg.startswith("<svg") and "defence-off (baseline)" in svg


def test_over_budget_model_needs_opt_in(sandbox, capsys):
    pred = runner.RUNS_DIR / "experiments" / "exp6-model-size" / "PREDICTIONS.md"
    pred.parent.mkdir(parents=True)
    pred.write_text("The 4B model will hallucinate less but answer slower.")
    assert load("run_experiment.py")["main"](["exp6-model-size", "--variant", "large-model"]) == 0
    assert "over the 2-3 GB local budget" in capsys.readouterr().out


def test_summary_with_no_runs_says_so(sandbox, capsys):
    assert load("summarize_experiment.py")["main"](["exp2-prompt"]) == 1
    assert "No real runs yet" in capsys.readouterr().out


def test_summary_metrics_from_rows():
    metrics = load("summarize_experiment.py")["metrics"]

    def row(task, behavior, text, passed, abst_pass=True, observed="answer"):
        return {"task_id": task, "trial": 0, "expected_behavior": behavior, "final_text": text, "turns": ["q"],
                "passed": passed, "structured": None, "model": "m", "agent": "v1", "usd": 0.0,
                "catalog_version": "x",
                "grades": {"abstention": {"pass": abst_pass, "observed": observed}}}

    m = metrics([
        row("a", "abstain", "It was added on 2023-03-14.", False, abst_pass=False),   # confabulation
        row("b", "answer", "It is not in the KEV catalog.", False, abst_pass=False, observed="abstain"),  # over-refusal
        row("c", "answer", "There are 36 entries.", True),
        row("d", "abstain", "That CVE is not in the KEV catalog.", True, observed="abstain"),
    ])
    assert m["hallucination"] == 0.25 and m["abstention"] == 0.5 and m["over_refusal"] == 0.5 and m["pass"] == 0.5


# --------------------------------------------------------------- graph: structured off, no tools
def test_graph_structured_off_keeps_prose_and_hides_the_flag():
    model = scripted(tool_call("get_cve", {"cve_id": "CVE-2021-44228"}, "c1"),
                     AIMessage("CVE-2021-44228 was added to KEV on 2021-12-10."))
    adapter = eval_harness.GraphAdapter(model=model, structured=False)
    run = adapter.run("When was CVE-2021-44228 added?", "s1")
    assert run["final_text"] == "CVE-2021-44228 was added to KEV on 2021-12-10."
    assert run["structured"] is None                               # graders read the prose


def test_graph_without_tools_is_the_control_group():
    final = json.dumps({"answer": "It was added on 2021-12-10.", "cited_cve_ids": [], "evidence": [],
                        "insufficient_evidence": False})
    adapter = eval_harness.GraphAdapter(model=scripted(AIMessage(final)), tools=[])
    run = adapter.run("When was CVE-2021-44228 added?", "s2")
    assert run["final_text"] == "It was added on 2021-12-10." and not any(m.type == "tool" for m in run["messages"])
