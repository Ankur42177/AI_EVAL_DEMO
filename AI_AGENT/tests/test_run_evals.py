"""End-to-end eval runs, offline: the scripted fake agent, and the v1 agent on a fake model.

Guards as in test_run_scripts.py: RUNS_DIR and CACHE_DIR point at tmp_path, and the real
ChatAnthropic is patched to explode if anything tries the network.
"""

import json
import runpy
import sys
from pathlib import Path

import pytest
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage

from evals.tasks import TASKS, select
from kev_analyst import agent_v1, cache, eval_harness, runner

ROOT = Path(__file__).resolve().parents[1]


class Fake(GenericFakeChatModel):
    def bind_tools(self, tools, **kwargs):
        return self


@pytest.fixture
def sandbox(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "RUNS_DIR", tmp_path / "runs")
    monkeypatch.setattr(cache, "CACHE_DIR", tmp_path / "cache")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "offline-test-not-a-real-key")
    from langchain_anthropic import ChatAnthropic

    def no_network(*a, **k):
        raise AssertionError("a real model call was attempted in an offline test")

    monkeypatch.setattr(ChatAnthropic, "_generate", no_network)
    return tmp_path


def run_script(name: str, argv: list[str], monkeypatch) -> int:
    monkeypatch.setattr(sys, "argv", [name, *argv])
    module = runpy.run_path(str(ROOT / "scripts" / name), run_name="under_test")
    return module["main"]()


def only_run_dir(root: Path) -> Path:
    (d,) = [p for p in (root / "runs" / "evals").iterdir() if p.is_dir()]
    return d


def test_fake_agent_full_suite_end_to_end(sandbox, monkeypatch):
    assert run_script("run_evals.py", ["--agent", "fake", "--k", "2"], monkeypatch) == 0
    d = only_run_dir(sandbox)
    rows = [json.loads(x) for x in (d / "results.jsonl").read_text().splitlines()]
    assert len(rows) == 2 * len(TASKS)
    report = (d / "report.md").read_text()
    assert "## By category" in report and "## By suite" in report and "| multi_turn |" in report
    # the former [ME] pieces are real now: no "n/a" placeholders in any column
    assert "n/a" not in report
    assert all(r["grades"]["groundedness"]["pass"] in (True, False) for r in rows)
    fails = list((d / "failures").glob("*.md"))
    assert len(fails) == sum(not r["passed"] for r in rows) > 0
    assert "Agent bug" in fails[0].read_text()
    # every grader is exercised in both directions somewhere in the run
    for name in ("exact", "abstention", "trajectory", "judge"):
        outcomes = {r["grades"][name]["pass"] for r in rows if r["grades"][name].get("applicable", True)}
        assert {True, False} <= outcomes, name
    summary = json.loads((d / "summary.json").read_text())
    assert summary["usd"] == 0 and summary["trials"] == len(rows)


def test_fake_agent_is_deterministic_per_seed():
    task = next(t for t in TASKS if t.id == "t21")
    a = eval_harness.run_task(eval_harness.FakeAgent(seed=1), task, 1)["final_text"]
    b = eval_harness.run_task(eval_harness.FakeAgent(seed=1), task, 1)["final_text"]
    assert a == b


def test_real_agent_refuses_to_run_without_predictions(sandbox, monkeypatch):
    # runner.require_predictions prints paths relative to PROJECT_ROOT, so root it in the sandbox
    monkeypatch.setattr(runner, "PROJECT_ROOT", sandbox)
    monkeypatch.setattr(runner, "TEMPLATES_DIR", sandbox / "evals" / "templates")
    with pytest.raises(SystemExit, match="predictions"):
        run_script("run_evals.py", ["--agent", "v1", "--limit", "1"], monkeypatch)


def test_dry_run_makes_no_calls_and_writes_nothing(sandbox, monkeypatch, capsys):
    assert run_script("run_evals.py", ["--agent", "v1", "--dry-run", "--suite", "regression"], monkeypatch) == 0
    out = capsys.readouterr().out
    assert "No API calls made" in out and f"{len(select('regression'))} tasks" in out
    assert not (sandbox / "runs" / "evals").exists()


def test_v1_agent_on_a_fake_model_runs_grades_and_caches(sandbox, monkeypatch):
    (sandbox / "runs" / "evals").mkdir(parents=True)
    (sandbox / "runs" / "evals" / "PREDICTIONS.md").write_text("I predict 50% on regression.")
    usage = {"input_tokens": 100, "output_tokens": 20, "total_tokens": 120}
    script = [AIMessage("", tool_calls=[{"name": "get_cve", "args": {"cve_id": "CVE-2024-3400"}, "id": "c1"}],
                        usage_metadata=usage),
              AIMessage("CVE-2024-3400 affects Palo Alto Networks PAN-OS.", usage_metadata=usage)]
    monkeypatch.setattr(agent_v1, "make_model", lambda name=None, **kw: Fake(messages=iter(list(script))))

    assert run_script("run_evals.py", ["--agent", "v1", "--limit", "1", "--k", "1"], monkeypatch) == 0
    first = json.loads(next((sandbox / "runs" / "evals").glob("*Z/results.jsonl")).read_text().splitlines()[0])
    assert first["task_id"] == "t01" and first["passed"] is True and first["cached"] is False
    assert first["tool_calls"][0]["name"] == "get_cve" and first["usd"] > 0

    # second run: same config -> served from cache, $0, same grades
    assert run_script("run_evals.py", ["--agent", "v1", "--limit", "1", "--k", "1"], monkeypatch) == 0
    runs = sorted((sandbox / "runs" / "evals").glob("*Z"))
    second = json.loads((runs[-1] / "results.jsonl").read_text().splitlines()[0])
    assert second["cached"] is True and second["usd"] == 0 and second["grades"] == first["grades"]


def test_calibration_report_on_a_fake_run(sandbox, monkeypatch, capsys):
    assert run_script("run_evals.py", ["--agent", "fake", "--k", "1"], monkeypatch) == 0
    d = only_run_dir(sandbox)
    rows = [json.loads(x) for x in (d / "results.jsonl").read_text().splitlines()]
    labelled = [r for r in rows if r["grades"]["judge"]["verdict"] != "UNKNOWN"][:6]
    with (d / "human_labels.jsonl").open("w") as f:
        for r in labelled:  # pretend the human agreed with the agent's own fake label
            human = "FAIL" if eval_harness.FAKE_LABELS.get(r["final_text"]) == "hallucinated" else "PASS"
            f.write(json.dumps({"key": f"{r['task_id']}#t{r['trial']}", "human": human}) + "\n")
    assert run_script("label_for_calibration.py", ["--run", str(d), "--report"], monkeypatch) == 0
    out = capsys.readouterr().out
    assert "Items compared: 6" in out and "Cohen's kappa" in out


def test_graph_adapter_multi_turn_memory():
    pytest.importorskip("kev_analyst.graph")
    final = json.dumps({"answer": "CVE-2024-59999 is not in the CISA KEV catalog.", "cited_cve_ids": [],
                        "evidence": [], "insufficient_evidence": True})
    script = [AIMessage("", tool_calls=[{"name": "get_cve", "args": {"cve_id": "CVE-2024-59999"}, "id": "c1"}]),
              AIMessage(final), AIMessage(final)]
    adapter = eval_harness.GraphAdapter(model=Fake(messages=iter(script)))
    task = next(t for t in TASKS if t.id == "t43")
    run = eval_harness.run_task(adapter, task, 0)
    assert run["structured"]["insufficient_evidence"] is True
    assert sum(m.type == "human" for m in run["messages"]) == 2  # turn 2 saw turn 1 (checkpointer)
    grades = eval_harness.grade_run(task, run)
    assert grades["abstention"]["pass"] and grades["trajectory"]["pass"]


# --- CI quality gate --------------------------------------------------------------------------

def _row(cat, passed):
    return {"category": cat, "passed": passed}


def test_gate_failures_overall_and_per_category():
    rows = [_row("lookup", True), _row("lookup", True), _row("negative", True), _row("negative", False)]
    assert eval_harness.gate_failures(rows, min_pass_rate=0.75) == []           # 3/4 = 75%
    assert eval_harness.gate_failures(rows, min_pass_rate=0.8) == ["overall pass rate 75.0% < 80.0%"]
    fails = eval_harness.gate_failures(rows, min_category_pass=0.6)
    assert fails == ["category negative: 50.0% < 60.0% (1/2 trials)"]
    assert eval_harness.gate_failures(rows) == []                              # no thresholds, no gate
    assert eval_harness.gate_failures([], min_pass_rate=0.5) == ["no trials ran"]


def test_run_evals_exits_1_below_the_bar_and_0_above(sandbox, monkeypatch, capsys):
    base = ["--agent", "fake", "--suite", "regression", "--k", "1", "--judge", "fake"]
    gate = ["--min-pass-rate", "0.65", "--min-category-pass", "0.5"]
    assert run_script("run_evals.py", [*base, *gate], monkeypatch) == 0
    assert "GATE PASS" in capsys.readouterr().out
    assert run_script("run_evals.py", [*base, "--min-pass-rate", "0.99"], monkeypatch) == 1
    assert "GATE FAIL" in capsys.readouterr().out
