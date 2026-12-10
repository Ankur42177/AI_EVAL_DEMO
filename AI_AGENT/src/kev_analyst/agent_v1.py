"""Phase 2: the first agent, built with langchain's create_agent.

create_agent compiles a small LangGraph graph for us:

    START -> model --(AIMessage has tool_calls?)--> tools -> model -> ... -> END
                    \\--(no tool_calls)------------------------------------> END

The "model" node calls the chat model with the tool schemas bound; the "tools" node runs
every requested tool and appends one ToolMessage per call; the loop repeats until the model
answers without asking for a tool. Phase 3 rebuilds exactly this by hand with StateGraph.
"""

from __future__ import annotations

import json
from collections.abc import Sequence

from langchain.agents import create_agent
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, ToolMessage

from kev_analyst.config import make_model
from kev_analyst.tools import TOOLS

# Deliberately minimal. It does NOT ask for citations or permit abstention: that is Phase 5
# experiment 2, and the baseline must not already contain the fix we want to measure.
SYSTEM_PROMPT_V1 = (
    "You are a security analyst assistant. You answer questions about the CISA Known "
    "Exploited Vulnerabilities (KEV) catalog. Use the tools to look up facts."
)

DEFAULT_RECURSION_LIMIT = 12  # graph steps; one tool round trip is two steps (model + tools)


def build_agent(model=None, tools: Sequence = TOOLS, system_prompt: str = SYSTEM_PROMPT_V1,
                effort: str | None = None, temperature: float | None = None, **kwargs):
    """Return a compiled agent graph. `model` may be a chat model object or a
    'provider:model' string; None means AGENT_MODEL from the environment."""
    if model is None or isinstance(model, str):
        model = make_model(model, effort=effort, temperature=temperature)
    return create_agent(model, tools=list(tools), system_prompt=system_prompt, **kwargs)


def ask(agent, question: str, recursion_limit: int = DEFAULT_RECURSION_LIMIT) -> list[BaseMessage]:
    result = agent.invoke(
        {"messages": [HumanMessage(question)]},
        config={"recursion_limit": recursion_limit},
    )
    return result["messages"]


def final_answer(messages: Sequence[BaseMessage]) -> str:
    """Text of the last AIMessage (thinking blocks excluded)."""
    for m in reversed(messages):
        if isinstance(m, AIMessage):
            return m.text
    return ""


def tool_calls(messages: Sequence[BaseMessage]) -> list[dict]:
    """Every tool call with its result, in order: [{name, args, id, output}]."""
    outputs = {m.tool_call_id: m.content for m in messages if isinstance(m, ToolMessage)}
    calls = []
    for m in messages:
        if isinstance(m, AIMessage):
            for tc in m.tool_calls:
                calls.append({"name": tc["name"], "args": tc["args"], "id": tc["id"],
                              "output": outputs.get(tc["id"])})
    return calls


def format_trajectory(messages: Sequence[BaseMessage], max_output_chars: int = 400) -> str:
    """Human-readable trajectory: AIMessage(tool_calls) -> ToolMessage -> ... -> final answer."""
    lines = []
    step = 0
    for m in messages:
        if isinstance(m, HumanMessage):
            lines.append(f"USER       {m.text}")
        elif isinstance(m, AIMessage):
            step += 1
            usage = m.usage_metadata or {}
            tok = f"[in={usage.get('input_tokens', '?')} out={usage.get('output_tokens', '?')}]"
            if m.tool_calls:
                for tc in m.tool_calls:
                    lines.append(f"AI #{step:<5} calls {tc['name']}({json.dumps(tc['args'])}) {tok}")
            else:
                lines.append(f"AI #{step:<5} FINAL {tok}: {m.text}")
        elif isinstance(m, ToolMessage):
            out = str(m.content)
            out = out if len(out) <= max_output_chars else out[:max_output_chars] + "…"
            lines.append(f"TOOL       {m.name} -> {out}")
    return "\n".join(lines)


def print_trajectory(result_or_messages) -> None:
    """Accepts the dict returned by agent.invoke(...) or its list of messages."""
    messages = result_or_messages["messages"] if isinstance(result_or_messages, dict) else result_or_messages
    print(format_trajectory(messages))
