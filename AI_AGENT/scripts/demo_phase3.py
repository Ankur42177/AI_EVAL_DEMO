"""Phase 3 demo: the hand-built LangGraph agent, offline, with a scripted fake model.

    uv run python scripts/demo_phase3.py            # sections (a)-(f)
    uv run python scripts/demo_phase3.py resume     # (c) part 2: continue a thread in a NEW process

The fake model replays answers we wrote, but the tools are REAL: every ToolMessage you see
came from the KEV snapshot. No API key, no network, no cost.
"""

from __future__ import annotations

import json
import subprocess
import sys

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from kev_analyst.agent_v1 import format_trajectory
from kev_analyst.checkpointing import CHECKPOINT_DB, memory_checkpointer, sqlite_checkpointer
from kev_analyst.fakes import final_json, scripted, tool_call
from kev_analyst.graph import ask, build_graph, run_config

RESUME_THREAD = "demo-resume"


def heading(title: str) -> None:
    print(f"\n{'=' * 78}\n{title}\n{'=' * 78}")


def short(obj, n: int = 110) -> str:
    s = obj if isinstance(obj, str) else repr(obj)
    return s if len(s) <= n else s[: n - 1] + "…"


def log4shell_script():
    return scripted(
        tool_call("get_cve", {"cve_id": "CVE-2021-44228"}, "c1", "Let me look that up."),
        final_json("CVE-2021-44228 (Apache Log4j2) was added to KEV on 2021-12-10.",
                   ["CVE-2021-44228"], ["date_added: 2021-12-10"]),
    )


def section_a() -> None:
    heading("(a) One full trajectory: agent -> tools -> agent -> finalize")
    answer, state = ask(build_graph(log4shell_script()), "When was Log4Shell added to KEV?")
    print(format_trajectory(state["messages"]))
    print("\nStructured final answer:")
    print(json.dumps(answer.model_dump(), indent=2))
    print(f"\nThis run's evidence: {len(state['tool_evidence'])} tool output(s), "
          f"from {[e['tool'] for e in state['tool_evidence']]}")


def section_b() -> None:
    heading("(b) Multi-turn memory: same thread_id remembers, a new thread_id does not")
    model = scripted(
        tool_call("count_kev", {"vendor": "Microsoft"}, "m1"),
        final_json("KEV lists 394 Microsoft entries.", evidence=["count: 394"]),
        tool_call("count_kev", {"vendor": "Microsoft", "added_after": "2024-01-01",
                                "added_before": "2024-12-31"}, "m2"),
        final_json("Of those, 36 were added in 2024.", evidence=["count: 36"]),
        final_json("I don't know which vendor you mean; please name it.", insufficient=True),
    )
    g = build_graph(model, checkpointer=memory_checkpointer())
    for thread, q in [("alice", "How many Microsoft entries are in KEV?"),
                      ("alice", "And how many of those were added in 2024?"),
                      ("bob", "And how many of those were added in 2024?")]:
        answer, state = ask(g, q, thread_id=thread)
        print(f"[{thread}] Q: {q}\n         A: {answer.answer}   "
              f"(messages on thread: {len(state['messages'])}, evidence this run: {len(state['tool_evidence'])})")
    print("\nalice's 2nd question worked because the checkpointer replayed turn 1's messages; "
          "bob's thread starts empty.")


def section_c() -> None:
    heading("(c) Resume from SQLite in a NEW process")
    CHECKPOINT_DB.unlink(missing_ok=True)
    saver = sqlite_checkpointer()
    g = build_graph(log4shell_script(), checkpointer=saver)
    answer, _ = ask(g, "When was Log4Shell added to KEV?", thread_id=RESUME_THREAD)
    saver.conn.close()
    print(f"Process 1 answered: {answer.answer}")
    print(f"Saved to {CHECKPOINT_DB.relative_to(CHECKPOINT_DB.parents[1])} under thread_id={RESUME_THREAD!r}.")
    print("Now starting process 2 (same as running: uv run python scripts/demo_phase3.py resume)\n", flush=True)
    subprocess.run([sys.executable, __file__, "resume"], check=True)


def resume() -> None:
    """Runs in a separate process: nothing in memory, only the SQLite file."""
    saver = sqlite_checkpointer()
    model = scripted(final_json("Its KEV due date was 2021-12-24, two weeks after it was added.",
                                ["CVE-2021-44228"], insufficient=False))
    g = build_graph(model, checkpointer=saver)
    before = g.get_state(run_config(RESUME_THREAD)).values.get("messages", [])
    print(f"Process 2 loaded {len(before)} messages for {RESUME_THREAD!r} from disk:")
    for m in before:
        print(f"   {type(m).__name__:<12} {short(m.text, 90)}")
    answer, state = ask(g, "And what was its due date?", thread_id=RESUME_THREAD)
    print(f"Process 2 answered: {answer.answer}  (thread now has {len(state['messages'])} messages)")
    print("Note: this run made no tool call, so its evidence is empty. The verify node "
          "(with_verify=True) would reject 2021-12-24 here, which is exactly why evidence is per run.")
    saver.conn.close()


def section_d() -> None:
    heading("(d) get_state_history: one checkpoint per super-step (newest first)")
    g = build_graph(log4shell_script(), checkpointer=memory_checkpointer())
    ask(g, "When was Log4Shell added to KEV?", thread_id="history")
    for snap in g.get_state_history(run_config("history")):
        last = snap.values.get("messages", [None])[-1] if snap.values.get("messages") else None
        print(f"step {snap.metadata['step']:>2}  next={snap.next!s:<16} "
              f"messages={len(snap.values.get('messages', []))}  last={type(last).__name__ if last else '-'}")
    print("\nEach snapshot has a checkpoint_id; passing it in config lets you replay or fork from "
          "that step ('time travel').")


def section_e() -> None:
    heading('(e) Streaming with version="v2": every chunk is {"type", "ns", "data"}')
    inp = {"messages": [HumanMessage("When was Log4Shell added to KEV?")]}

    print('\n-- stream_mode="updates": one chunk per node, only what that node changed')
    for chunk in build_graph(log4shell_script()).stream(inp, stream_mode="updates", version="v2"):
        node, update = next(iter(chunk["data"].items()))
        print(f"   {node:<10} -> keys {sorted(update)}")

    print('\n-- stream_mode="values": the WHOLE state after every super-step')
    for chunk in build_graph(log4shell_script()).stream(inp, stream_mode="values", version="v2"):
        print(f"   messages={len(chunk['data'].get('messages', []))}  "
              f"evidence={len(chunk['data'].get('tool_evidence', []))}  final={'set' if chunk['data'].get('final') else '-'}")

    print('\n-- stream_mode="messages": LLM tokens as they are generated, plus whole messages from other nodes')
    for chunk in build_graph(log4shell_script()).stream(inp, stream_mode="messages", version="v2"):
        msg, meta = chunk["data"]
        what = "tool_call_chunk" if getattr(msg, "tool_call_chunks", None) else short(msg.content, 40)
        print(f"   node={meta['langgraph_node']:<9} {type(msg).__name__:<15} {what!r}")
    print("\nUse: updates for progress/logging, values for debugging state, messages for a "
          "typing-style UI. Combine them with stream_mode=[...].")


def section_f() -> None:
    heading("(f) Hitting the recursion limit")
    endless = scripted(*[tool_call("count_kev", {}, f"x{i}") for i in range(50)])
    g = build_graph(endless, checkpointer=memory_checkpointer())
    answer, _ = ask(g, "Count forever", thread_id="loop", recursion_limit=6)
    print(f"recursion_limit=6 -> GraphRecursionError caught -> abstention:\n   {answer.answer}")
    msgs = g.get_state(run_config("loop")).values["messages"]
    print(f"Saved history ends with {type(msgs[-1]).__name__}: every tool_call was answered "
          f"({sum(isinstance(m, ToolMessage) for m in msgs)} ToolMessages for "
          f"{sum(len(m.tool_calls) for m in msgs if isinstance(m, AIMessage))} calls), so the thread stays usable.")
    print("Default limit in langgraph 1.3.0 is 10007, effectively no cap; we set 25.")


if __name__ == "__main__":
    if sys.argv[1:] == ["resume"]:
        resume()
    else:
        for section in (section_a, section_b, section_c, section_d, section_e, section_f):
            section()
