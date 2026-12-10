"""Phase 3: the hand-built LangGraph agent, tested OFFLINE with scripted fake models.

The fake model replays AIMessages we write, so these tests check the graph's wiring
(routing, tools, state, checkpoints), not the model's intelligence.
"""

import json
import subprocess
import sys

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from kev_analyst.checkpointing import memory_checkpointer, sqlite_checkpointer
from kev_analyst.fakes import ScriptedChatModel, final_json, scripted, tool_call
from kev_analyst.graph import ask, build_graph, parse_final, run_config
from kev_analyst.state import RESET, evidence_reducer

# Shared scripted fake (streams tool calls correctly; see kev_analyst/fakes.py).
Scripted = ScriptedChatModel
call = tool_call
final = final_json


LOG4SHELL_FINAL = final("CVE-2021-44228 was added on 2021-12-10.", ["CVE-2021-44228"])


# ---------------------------------------------------------------- routing and tools
def test_tool_round_trip_then_structured_final():
    g = build_graph(scripted(call("get_cve", {"cve_id": "CVE-2021-44228"}, "c1"), LOG4SHELL_FINAL))
    answer, state = ask(g, "When was Log4Shell added?")
    assert [type(m) for m in state["messages"]] == [HumanMessage, AIMessage, ToolMessage, AIMessage]
    assert answer.cited_cve_ids == ["CVE-2021-44228"] and not answer.insufficient_evidence
    # the REAL tool ran against the snapshot and its output was captured as evidence
    assert state["tool_evidence"][0]["tool"] == "get_cve"
    assert '"date_added":"2021-12-10"' in state["tool_evidence"][0]["output"]


def test_no_tool_calls_goes_straight_to_finalize():
    _, state = ask(build_graph(scripted(final("I don't know.", insufficient=True))), "?")
    assert [type(m) for m in state["messages"]] == [HumanMessage, AIMessage]
    assert state["tool_evidence"] == [] and state["final"]["insufficient_evidence"] is True


def test_parallel_calls_each_get_a_tool_message_and_evidence():
    two = AIMessage("", tool_calls=[{"name": "count_kev", "args": {"vendor": "Microsoft"}, "id": "a"},
                                    {"name": "count_kev", "args": {"vendor": "Ivanti"}, "id": "b"}])
    _, state = ask(build_graph(scripted(two, final("394 and 38."))), "Microsoft vs Ivanti?")
    tool_msgs = [m for m in state["messages"] if isinstance(m, ToolMessage)]
    assert [m.tool_call_id for m in tool_msgs] == ["a", "b"]
    assert [json.loads(e["output"])["count"] for e in state["tool_evidence"]] == [394, 38]


def test_unknown_tool_becomes_an_error_tool_message_not_a_crash():
    _, state = ask(build_graph(scripted(call("get_cvss", {"cve_id": "x"}, "u"), final("No CVSS in KEV.", insufficient=True))), "CVSS?")
    msg = next(m for m in state["messages"] if isinstance(m, ToolMessage))
    assert msg.status == "error" and "Unknown tool 'get_cvss'" in msg.content and "get_cve" in msg.content


def test_tool_exception_becomes_an_error_tool_message():
    from langchain_core.tools import tool

    @tool
    def boom(x: str) -> str:
        """Always fails."""
        raise RuntimeError("disk on fire")

    _, state = ask(build_graph(scripted(call("boom", {"x": "1"}, "b"), final("failed", insufficient=True)), tools=[boom]), "?")
    msg = next(m for m in state["messages"] if isinstance(m, ToolMessage))
    assert msg.status == "error" and "disk on fire" in msg.content


# ---------------------------------------------------------------- per-run evidence
def test_evidence_reducer_appends_and_resets():
    assert evidence_reducer([{"a": 1}], [{"b": 2}]) == [{"a": 1}, {"b": 2}]
    assert evidence_reducer([{"a": 1}], RESET) == []
    assert evidence_reducer(None, None) == []


def test_evidence_is_reset_between_runs_on_the_same_thread():
    model = scripted(call("get_cve", {"cve_id": "CVE-2021-44228"}, "c1"), LOG4SHELL_FINAL,
                     final("Yes, as I said, 2021-12-10."))
    g = build_graph(model, checkpointer=memory_checkpointer())
    _, first = ask(g, "When was Log4Shell added?", thread_id="t")
    _, second = ask(g, "Are you sure?", thread_id="t")
    assert len(first["tool_evidence"]) == 1
    # run 2 looked nothing up: the verify node must not see run 1's outputs as evidence
    assert second["tool_evidence"] == []
    # ...but the conversation itself is remembered
    assert len(second["messages"]) == 6


# ---------------------------------------------------------------- structured answer
def test_parse_final_accepts_fenced_json_and_reports_errors():
    ok, err = parse_final('```json\n{"answer": "x", "cited_cve_ids": [], "evidence": [], "insufficient_evidence": false}\n```')
    assert ok is not None and ok.answer == "x" and err is None
    assert parse_final("just prose")[1] == "The reply contained no JSON object."
    assert "Invalid JSON" in parse_final('{"answer": }')[1]
    assert "insufficient_evidence" in parse_final('{"answer": "x", "insufficient_evidence": "maybe"}')[1]


def test_unparseable_final_gets_one_repair_with_the_error():
    _, state = ask(build_graph(scripted(AIMessage("It was added in 2021."), LOG4SHELL_FINAL)), "When?")
    repair = next(m for m in state["messages"] if isinstance(m, HumanMessage) and m.name == "format_repair")
    assert "no JSON object" in repair.content
    assert state["repair_attempts"] == 1 and state["final"]["cited_cve_ids"] == ["CVE-2021-44228"]


def test_unparseable_twice_is_marked_insufficient_not_trusted():
    answer, _ = ask(build_graph(scripted(AIMessage("prose 1"), AIMessage("prose 2"))), "When?")
    assert answer.insufficient_evidence is True and answer.answer == "prose 2"


# ---------------------------------------------------------------- recursion limit
def endless_tool_calls():
    return scripted(*[call("count_kev", {}, f"x{i}") for i in range(100)])


def test_recursion_limit_becomes_an_abstention():
    answer, state = ask(build_graph(endless_tool_calls()), "loop", recursion_limit=6)
    assert state["recursion_limit_hit"] is True
    assert answer.insufficient_evidence is True and "6 steps" in answer.answer


def test_thread_is_usable_after_hitting_the_limit():
    model = Scripted(messages=iter([*[call("count_kev", {}, f"x{i}") for i in range(3)],
                                    final("Total 1819.")]))
    g = build_graph(model, checkpointer=memory_checkpointer())
    ask(g, "loop", thread_id="r", recursion_limit=4)
    msgs = g.get_state(run_config("r")).values["messages"]
    # every tool call in the history has an answer (APIs reject dangling tool_calls)
    answered = {m.tool_call_id for m in msgs if isinstance(m, ToolMessage)}
    asked = {c["id"] for m in msgs if isinstance(m, AIMessage) for c in m.tool_calls}
    assert asked <= answered
    answer, _ = ask(g, "Try again", thread_id="r")
    assert answer.answer == "Total 1819."


# ---------------------------------------------------------------- verify wiring (stand-in)
def test_verify_wiring_loops_back_once_then_ends():
    """A stand-in verify (NOT the [ME] exercise): reject the first answer, accept the second."""
    seen = []

    def fake_verify(state):
        seen.append(state["final"]["answer"])
        n = state.get("verify_attempts", 0)
        if n == 0:
            return {"verify_attempts": 1, "final": None,
                    "messages": [HumanMessage("Ungrounded: 2099-01-01", name="verifier")]}
        return {"verify_attempts": n + 1}

    model = scripted(final("Added 2099-01-01."), LOG4SHELL_FINAL)
    answer, state = ask(build_graph(model, with_verify=True, verify_fn=fake_verify), "When?")
    assert seen == ["Added 2099-01-01.", "CVE-2021-44228 was added on 2021-12-10."]
    assert state["verify_attempts"] == 2 and answer.answer.endswith("2021-12-10.")
    assert any(isinstance(m, HumanMessage) and m.name == "verifier" for m in state["messages"])


def test_with_verify_false_has_no_verify_node():
    assert "verify" not in build_graph(scripted(LOG4SHELL_FINAL)).get_graph().nodes
    assert "verify" in build_graph(scripted(LOG4SHELL_FINAL), with_verify=True,
                                   verify_fn=lambda s: {}).get_graph().nodes


# ---------------------------------------------------------------- checkpointers
def test_threads_are_isolated():
    g = build_graph(scripted(final("one"), final("two")), checkpointer=memory_checkpointer())
    ask(g, "q1", thread_id="alice")
    ask(g, "q2", thread_id="bob")
    alice = g.get_state(run_config("alice")).values["messages"]
    bob = g.get_state(run_config("bob")).values["messages"]
    assert [m.text for m in alice if isinstance(m, HumanMessage)] == ["q1"]
    assert [m.text for m in bob if isinstance(m, HumanMessage)] == ["q2"]


def test_state_history_has_one_snapshot_per_super_step():
    g = build_graph(scripted(call("get_cve", {"cve_id": "CVE-2021-44228"}, "c1"), LOG4SHELL_FINAL),
                    checkpointer=memory_checkpointer())
    ask(g, "When?", thread_id="h")
    history = list(g.get_state_history(run_config("h")))
    # newest first; the first-ever snapshot is the empty input step
    assert history[0].next == () and history[-1].next == ("__start__",)
    # one snapshot per super-step, each saved BEFORE the node it names in .next runs:
    # input(-1) -> start_run(0) -> agent(1) -> tools(2) -> agent(3) -> finalize(4) -> done(5)
    assert [s.next for s in reversed(history)] == [
        ("__start__",), ("start_run",), ("agent",), ("tools",), ("agent",), ("finalize",), ()]


def test_sqlite_checkpointer_survives_a_new_process(tmp_path):
    db = tmp_path / "ck.db"
    saver = sqlite_checkpointer(db)
    g = build_graph(scripted(LOG4SHELL_FINAL), checkpointer=saver)
    ask(g, "When was Log4Shell added?", thread_id="persist")
    saver.conn.close()

    # a brand-new Python process opens the same file and sees the conversation
    code = (
        "from kev_analyst.checkpointing import sqlite_checkpointer\n"
        f"s = sqlite_checkpointer(__import__('pathlib').Path({str(db)!r}))\n"
        "t = s.get_tuple({'configurable': {'thread_id': 'persist'}})\n"
        "print(len(t.checkpoint['channel_values']['messages']))\n"
    )
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "2"


# ---------------------------------------------------------------- streaming
def test_streaming_modes_v2_shapes_and_tool_calls_survive_streaming():
    def model():
        return scripted(tool_call("get_cve", {"cve_id": "CVE-2021-44228"}, "c1", "Looking it up."),
                                  final_json("Added 2021-12-10.", ["CVE-2021-44228"]))

    inp = {"messages": [HumanMessage("When?")]}
    updates = list(build_graph(model()).stream(inp, stream_mode="updates", version="v2"))
    assert all(c["type"] == "updates" for c in updates)
    assert [next(iter(c["data"])) for c in updates] == ["start_run", "agent", "tools", "agent", "finalize"]

    chunks = list(build_graph(model()).stream(inp, stream_mode=["messages", "values"], version="v2"))
    tokens = [c["data"][0].content for c in chunks if c["type"] == "messages" and c["data"][1]["langgraph_node"] == "agent"]
    assert "".join(t for t in tokens if isinstance(t, str)).startswith("Looking it up.")
    final_values = [c["data"] for c in chunks if c["type"] == "values"][-1]
    # the tool call was rebuilt from streamed tool_call_chunks, so the tools node ran
    assert any(isinstance(m, ToolMessage) for m in final_values["messages"])
    assert final_values["final"]["answer"] == "Added 2021-12-10."
