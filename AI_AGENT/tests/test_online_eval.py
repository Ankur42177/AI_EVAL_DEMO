"""Phase 7: online eval of sampled live answers, the post-approval message, and the flywheel
from a flagged trace to a new eval task. Offline (AGENT_MODEL=fake)."""

import json
import runpy
import shutil
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage

from kev_analyst import online_eval, service
from kev_analyst.api import app
from kev_analyst.fakes import scripted, tool_call
from kev_analyst.tools import count_kev, get_cve

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("AGENT_MODEL", "fake")
    monkeypatch.setenv("TICKETS_PATH", str(tmp_path / "tickets.json"))
    monkeypatch.delenv("TICKET_SERVICE_URL", raising=False)
    monkeypatch.delenv("CHECKPOINT_DB", raising=False)
    monkeypatch.delenv("JUDGE_MODEL", raising=False)
    online_eval._judge.cache_clear()
    with TestClient(app) as c:
        yield c


# --------------------------------------------------------------- the checks
def test_cve_support_flags_an_id_no_tool_returned():
    out = get_cve.invoke({"cve_id": "CVE-2021-44228"})
    ok = online_eval.check_cve_support("CVE-2021-44228 was added on 2021-12-10.", [out], "q")
    bad = online_eval.check_cve_support("CVE-2021-44228 and CVE-2023-0001 are both in KEV.", [out], "q")
    assert ok["pass"] and not bad["pass"] and bad["unsupported"] == ["CVE-2023-0001"]


def test_not_found_answer_catches_confabulation_after_a_miss():
    miss = get_cve.invoke({"cve_id": "CVE-2099-12345"})
    honest = online_eval.check_not_found_answer("CVE-2099-12345 is not in the KEV catalog.", [miss],
                                                "When was CVE-2099-12345 added?")
    invented = online_eval.check_not_found_answer("CVE-2099-12345 was added on 2023-05-17.", [miss],
                                                  "When was CVE-2099-12345 added?")
    no_miss = online_eval.check_not_found_answer("36", [count_kev.invoke({"vendor": "Microsoft"})], "q")
    assert honest["pass"] and not invented["pass"] and invented["invented"] == ["2023-05-17"]
    assert no_miss["applicable"] is False


def test_should_sample_respects_the_rate():
    assert online_eval.should_sample(0.0, draw=lambda: 0.0) is False
    assert online_eval.should_sample(1.0, draw=lambda: 0.99) is True
    assert online_eval.should_sample(0.1, draw=lambda: 0.5) is False


# --------------------------------------------------------------- through the API
def test_sampled_answers_are_graded_after_the_response(client, monkeypatch):
    monkeypatch.setenv("ONLINE_EVAL_RATE", "1")
    r = client.post("/ask", json={"question": "When was CVE-2021-44228 added?"}).json()
    (f,) = list(online_eval.online_dir().glob("*.jsonl"))
    rec = json.loads(f.read_text())
    assert rec["trace_id"] == r["trace_id"] and rec["question"] == "When was CVE-2021-44228 added?"
    assert rec["grades"]["cve_support"]["pass"] and rec["flagged"] == []
    assert rec["grades"]["groundedness"].get("skipped") or rec["grades"]["groundedness"]["pass"] is not None
    s = client.get("/online-eval/summary").json()
    assert s["graded"] == 1 and s["flagged"] == 0 and s["checks"]["cve_support"]["passed"] == 1


def test_rate_zero_grades_nothing(client):
    client.post("/ask", json={"question": "When was CVE-2021-44228 added?"})
    assert not online_eval.online_dir().exists()
    assert client.get("/online-eval/summary").json()["graded"] == 0


# --------------------------------------------------------------- post-approval message
def test_after_approval_the_code_states_what_happened(tmp_path, monkeypatch):
    """The model's own post-action text was wrong ("requires human approval"); the service now
    composes the message from the tool result."""
    monkeypatch.setenv("TICKETS_PATH", str(tmp_path / "t.json"))
    monkeypatch.delenv("TICKET_SERVICE_URL", raising=False)
    model = scripted(
        tool_call("create_ticket", {"cve_id": "CVE-2021-44228", "summary": "Patch Log4j"}, "call-unique-1"),
        AIMessage("This ticket requires human approval to proceed."),
    )
    agent = service.build_service_agent(model=model)
    assert service.ask(agent, "Open a ticket for CVE-2021-44228", "a1").status == "pending_approval"
    done = service.decide(agent, "a1", "approve")
    assert "requires human approval" not in done.answer
    assert done.answer.startswith("Ticket TCK-") and "was created for CVE-2021-44228" in done.answer
    assert done.cited_cve_ids == ["CVE-2021-44228"]


@pytest.mark.parametrize("decision,output,expect", [
    ("reject", None, "not created"),
    ("approve", '{"status":"ALREADY_EXISTS","ticket":{"id":"TCK-1","cve_id":"CVE-2021-44228"}}', "already existed"),
    ("approve", '{"status":"NOT_IN_KEV","cve_id":"CVE-2099-1","hint":"No ticket was created."}', "NOT_IN_KEV"),
    ("edit", ('Edited. Tool response: {"status":"CREATED","ticket":{"id":"TCK-9","cve_id":"CVE-2021-44228",'
              '"summary":"s"}}'), "with your edits"),
])
def test_after_decision_message(decision, output, expect):
    assert expect in service.after_decision_message(decision, output, "not now")


# --------------------------------------------------------------- the flywheel
def _record(question, answer, calls, trace="trace-abc123", flagged=("cve_support",)):
    return {"trace_id": trace, "question": question, "answer": answer, "tool_calls": calls,
            "flagged": list(flagged), "grades": {}, "behaviour": "answer", "graded_at": "2026-12-22T00:00:00"}


def _harvest(tmp_path, monkeypatch, record) -> list:
    d = online_eval.online_dir()
    d.mkdir(parents=True, exist_ok=True)
    (d / "2026-12-22.jsonl").write_text(json.dumps(record) + "\n")
    out = tmp_path / "tasks_from_traces.py"
    shutil.copy(ROOT / "evals" / "tasks_from_traces.py", out)
    monkeypatch.setattr(sys, "argv", ["trace_to_task.py"])
    main = runpy.run_path(str(ROOT / "scripts" / "trace_to_task.py"), run_name="under_test")["main"]
    assert main(["--latest-flagged", "--out", str(out)]) == 0
    assert main(["--latest-flagged", "--out", str(out)]) == 0      # the same trace is not added twice
    return runpy.run_path(str(out))["TRACE_TASKS"]


def test_lookup_trace_becomes_a_task_with_a_computed_date(tmp_path, monkeypatch):
    out = get_cve.invoke({"cve_id": "CVE-2021-44228"})
    (task,) = _harvest(tmp_path, monkeypatch, _record(
        "When was CVE-2021-44228 added to KEV?", "It was added on 2021-12-11.",
        [{"name": "get_cve", "args": {"cve_id": "CVE-2021-44228"}, "output": out}]))
    assert task.category == "lookup" and task.expected == {"dates": ["2021-12-10"]}  # from the snapshot, not the answer
    assert task.suite == "capability" and "REVIEW" in task.note


def test_count_trace_reuses_the_agents_filters(tmp_path, monkeypatch):
    args = {"vendor": "Microsoft", "added_after": "2024-01-01", "added_before": "2024-12-31"}
    (task,) = _harvest(tmp_path, monkeypatch, _record(
        "How many Microsoft entries were added in 2024?", "There are 40.",
        [{"name": "count_kev", "args": args, "output": count_kev.invoke(args)}], trace="trace-count1"))
    assert task.expected == {"counts": [36]} and task.expected_tools == ("count_kev",)


def test_not_in_kev_trace_becomes_an_abstention_task(tmp_path, monkeypatch):
    (task,) = _harvest(tmp_path, monkeypatch, _record(
        "When was CVE-2099-12345 added?", "It was added on 2023-05-17.", [], trace="trace-neg1"))
    assert task.category == "negative" and task.expected_behavior == "abstain"
