"""Phase 3: the agent rebuilt by hand as a LangGraph StateGraph.

    START -> start_run -> agent --(tool_calls?)--> tools -> agent -> ...
                            \\--(no tool_calls)--> finalize --(parsed)--> [verify] -> END
                                                      |  \\--(unparseable, 1st time)--> agent
                                                      verify --(1st failure: final=None)--> agent

What create_agent did for us in Phase 2, and where it lives here:
  * bound the tool schemas to the model            -> build_graph: model.bind_tools(tools)
  * prepended the system prompt on every call      -> agent node
  * ran the requested tools, one ToolMessage each  -> tools node
  * looped model <-> tools until no tool_calls     -> route_after_agent
  * (optional) structured output                   -> finalize node (parse + validate + 1 repair)
What we add that create_agent did not: per-run evidence capture, a parse-and-repair step for
the final answer, an optional verify node, and a recursion limit that ends in an abstention.

Structured answer: why parse-and-validate instead of response_format / ToolStrategy.
ToolStrategy works by forcing a tool call (tool_choice), which Claude Opus/Sonnet 5.5 reject
with HTTP 400. Provider-native structured output is provider-specific and we must also run on
local models (Ollama) and fake models. So the system prompt asks for a JSON object, we
validate it with Pydantic, and on failure we ask ONCE for a corrected reply with the exact
validation error. Portable, testable offline, and the failure mode is explicit.
"""

from __future__ import annotations

import json
import re
import uuid
from collections.abc import Callable, Sequence

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langgraph.errors import GraphRecursionError
from langgraph.graph import END, START, StateGraph
from pydantic import ValidationError

from kev_analyst.state import RESET, AgentState, FinalAnswer

DEFAULT_RECURSION_LIMIT = 25  # super-steps per run; one tool round trip = 2 (agent + tools)
MAX_REPAIRS = 1

SYSTEM_PROMPT_V3 = """You are a security analyst assistant for the CISA Known Exploited \
Vulnerabilities (KEV) catalog. Use the tools to look up every fact you state.

When you have finished using tools, reply with ONLY a JSON object, no other text:
{"answer": "<answer in plain prose>", "cited_cve_ids": ["CVE-..."], \
"evidence": ["<short fact copied from a tool output>"], "insufficient_evidence": false}

Write dates as YYYY-MM-DD. If the tools did not return what the question needs, set \
"insufficient_evidence": true and say in "answer" what is missing."""
# Note: requiring the insufficient_evidence field already gives the model a way to abstain.
# Phase 5 experiment 2 measures an explicit abstain-and-cite prompt on top of this.

# Phase 5 experiment 5 (structured output OFF): the same instructions with the JSON contract
# removed, so the ONLY difference is the answer format. The graph then keeps the prose as is.
SYSTEM_PROMPT_PROSE = """You are a security analyst assistant for the CISA Known Exploited \
Vulnerabilities (KEV) catalog. Use the tools to look up every fact you state.

When you have finished using tools, answer in plain prose. Write dates as YYYY-MM-DD. If the \
tools did not return what the question needs, say what is missing."""

# Phase 5 experiment 1 (no tools): the control group. Same format contract, no tools.
SYSTEM_PROMPT_NO_TOOLS = SYSTEM_PROMPT_V3.replace(
    "Use the tools to look up every fact you state.", "Answer from what you know.").replace(
    "When you have finished using tools, reply", "Reply").replace(
    "If the tools did not return what the question needs", "If you do not know").replace(
    "copied from a tool output", "you rely on")


# --------------------------------------------------------------------------- final answer
_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.MULTILINE)


def parse_final(text: str) -> tuple[FinalAnswer | None, str | None]:
    """Parse the model's final reply into a FinalAnswer. Returns (answer, None) or (None, error)."""
    s = _FENCE.sub("", text.strip()).strip()
    start, end = s.find("{"), s.rfind("}")
    if start == -1 or end <= start:
        return None, "The reply contained no JSON object."
    try:
        return FinalAnswer.model_validate(json.loads(s[start:end + 1])), None
    except json.JSONDecodeError as e:
        return None, f"Invalid JSON: {e.msg} at position {e.pos}."
    except ValidationError as e:
        return None, "JSON did not match the schema: " + "; ".join(
            f"{'.'.join(map(str, err['loc'])) or '(root)'}: {err['msg']}" for err in e.errors())


def abstention(reason: str) -> dict:
    return FinalAnswer(answer=reason, insufficient_evidence=True).model_dump()


# --------------------------------------------------------------------------- the graph
def build_graph(model=None, tools: Sequence | None = None, checkpointer=None, *,
                with_verify: bool = False, verify_fn: Callable[[AgentState], dict] | None = None,
                system_prompt: str | None = None, structured: bool = True):
    """Compile the hand-built agent.

    model: a chat model object, a "provider:model" string, or None (AGENT_MODEL from the env).
    verify_fn: the verify node to use when with_verify=True. Defaults to the [ME] exercise
    kev_analyst.verify.verify_node (which raises NotImplementedError until you write it).
    structured: True (default) = the JSON answer contract, parsed and repaired once.
    False = plain prose kept as the answer (Phase 5 experiment 5); system_prompt then
    defaults to SYSTEM_PROMPT_PROSE.
    """
    if system_prompt is None:
        system_prompt = SYSTEM_PROMPT_V3 if structured else SYSTEM_PROMPT_PROSE
    if model is None or isinstance(model, str):
        from kev_analyst.config import make_model
        model = make_model(model)
    if tools is None:
        from kev_analyst.tools import TOOLS
        tools = TOOLS
    tools = list(tools)
    tools_by_name = {t.name: t for t in tools}
    # The schemas the model sees; tool_choice stays "auto". No tools (experiment 1's control
    # group) = no binding at all: some providers reject an empty tool list.
    bound = model.bind_tools(tools) if tools else model

    def start_run(state: AgentState) -> dict:
        """Runs once per invoke: clear per-run fields, keep the conversation."""
        return {"tool_evidence": RESET, "verify_attempts": 0, "repair_attempts": 0, "final": None}

    def agent(state: AgentState) -> dict:
        response = bound.invoke([SystemMessage(system_prompt), *state["messages"]])
        return {"messages": [response]}

    def run_tools(state: AgentState) -> dict:
        """Hand-written stand-in for langgraph.prebuilt.ToolNode.

        Differences from ToolNode: we run calls sequentially (ToolNode can run them in
        parallel), we record each output as per-run evidence, and we turn unknown tools and
        exceptions into error ToolMessages ourselves. ToolNode also supports injected
        state/store args and tools that return Command; we need neither here.
        """
        last = state["messages"][-1]
        messages, evidence = [], []
        for call in last.tool_calls:
            tool = tools_by_name.get(call["name"])
            if tool is None:
                content, status = (f"Unknown tool {call['name']!r}. Available: "
                                   f"{', '.join(tools_by_name)}."), "error"
            else:
                try:
                    content, status = str(tool.invoke(call["args"])), "success"
                except Exception as err:  # noqa: BLE001 - backstop: a tool bug must not crash the run
                    content, status = f"Tool error: {type(err).__name__}: {err}. Fix the arguments and retry.", "error"
            messages.append(ToolMessage(content, tool_call_id=call["id"], name=call["name"], status=status))
            evidence.append({"tool": call["name"], "args": call["args"],
                             "tool_call_id": call["id"], "output": content})
        return {"messages": messages, "tool_evidence": evidence}

    def finalize(state: AgentState) -> dict:
        text = state["messages"][-1].text
        if not structured:  # experiment 5, "off": the prose IS the answer, nothing is parsed
            return {"final": FinalAnswer(answer=text or "No answer was produced.").model_dump()}
        parsed, error = parse_final(text)
        if parsed is not None:
            return {"final": parsed.model_dump()}
        if state.get("repair_attempts", 0) < MAX_REPAIRS:
            return {"repair_attempts": state.get("repair_attempts", 0) + 1,
                    "messages": [HumanMessage(
                        f"Your last reply could not be used. {error} Reply again with ONLY the "
                        "JSON object described in the instructions.", name="format_repair")]}
        # Unparseable twice: never present free text as a structured, checked answer.
        return {"final": FinalAnswer(answer=text or "No answer was produced.",
                                     insufficient_evidence=True).model_dump()}

    def route_after_agent(state: AgentState) -> str:
        last = state["messages"][-1]
        return "tools" if isinstance(last, AIMessage) and last.tool_calls else "finalize"

    def route_after_finalize(state: AgentState) -> str:
        if state.get("final") is None:
            return "agent"  # format repair
        return "verify" if with_verify else END

    def route_after_verify(state: AgentState) -> str:
        return "agent" if state.get("final") is None else END

    g = StateGraph(AgentState)
    g.add_node("start_run", start_run)
    g.add_node("agent", agent)
    g.add_node("tools", run_tools)
    g.add_node("finalize", finalize)
    g.add_edge(START, "start_run")
    g.add_edge("start_run", "agent")
    g.add_conditional_edges("agent", route_after_agent, ["tools", "finalize"])
    g.add_edge("tools", "agent")
    if with_verify:
        if verify_fn is None:
            from kev_analyst.verify import verify_node as verify_fn
        g.add_node("verify", verify_fn)
        g.add_conditional_edges("finalize", route_after_finalize, ["agent", "verify", END])
        g.add_conditional_edges("verify", route_after_verify, ["agent", END])
    else:
        g.add_conditional_edges("finalize", route_after_finalize, ["agent", END])
    return g.compile(checkpointer=checkpointer)


# --------------------------------------------------------------------------- running it
def run_config(thread_id: str | None = None, recursion_limit: int = DEFAULT_RECURSION_LIMIT) -> dict:
    config: dict = {"recursion_limit": recursion_limit}
    if thread_id is not None:
        config["configurable"] = {"thread_id": thread_id}
    return config


def ask(graph, question: str, thread_id: str | None = None,
        recursion_limit: int = DEFAULT_RECURSION_LIMIT) -> tuple[FinalAnswer, dict]:
    """Run one question. Returns (FinalAnswer, final state).

    A graph with a checkpointer needs a thread_id; we make one up if none is given.
    Hitting the recursion limit is not a crash for the user: it becomes an abstention.
    """
    if thread_id is None and graph.checkpointer is not None:
        thread_id = f"run-{uuid.uuid4().hex[:8]}"
    config = run_config(thread_id, recursion_limit)
    try:
        state = graph.invoke({"messages": [HumanMessage(question)]}, config=config)
    except GraphRecursionError:
        if graph.checkpointer is not None:
            _close_dangling_tool_calls(graph, config)
        final = abstention(f"I stopped after {recursion_limit} steps without reaching an answer.")
        return FinalAnswer.model_validate(final), {"final": final, "recursion_limit_hit": True}
    return FinalAnswer.model_validate(state["final"]), state


def _close_dangling_tool_calls(graph, config: dict) -> None:
    """If a run stopped right after the model asked for tools, the saved conversation ends in an
    AIMessage whose tool_calls have no ToolMessages. Most chat APIs reject that history on the
    next turn, so we answer each pending call with a 'cancelled' ToolMessage."""
    messages = graph.get_state(config).values.get("messages", [])
    if not messages or not isinstance(messages[-1], AIMessage) or not messages[-1].tool_calls:
        return
    graph.update_state(config, {"messages": [
        ToolMessage("Cancelled: the run hit its step limit.", tool_call_id=c["id"], name=c["name"], status="error")
        for c in messages[-1].tool_calls]}, as_node="tools")
