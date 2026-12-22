"""The agent as a service: guards, limits, human approval, and one call per HTTP request.

    POST /ask ──► input_guard (before_model) ──► model ──► output_check (after_model)
                                                  │            │
                                                  ▼            ▼
                                     tools / create_ticket ◄── HumanInTheLoopMiddleware
                                                               (interrupt: approve/edit/reject)

Limits per request: a recursion limit (graph steps), a model-call limit (ModelCallLimit
middleware) and a token budget (token_budget middleware). The checkpointer keeps each
thread_id's messages, so follow-up questions and paused approvals survive between requests.

Model selection: AGENT_MODEL=fake uses the rule-based FakeKevModel (no key needed);
anything else goes through config.make_model (init_chat_model).
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import uuid
from dataclasses import dataclass, field
from typing import Any

from langchain.agents.middleware import (
    AgentState,
    HumanInTheLoopMiddleware,
    ModelCallLimitMiddleware,
    after_model,
    before_model,
)
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from kev_analyst.agent_v1 import build_agent, final_answer, tool_calls
from kev_analyst.tickets import create_ticket
from kev_analyst.tools import TOOLS

MAX_QUESTION_CHARS = int(os.getenv("MAX_QUESTION_CHARS", "2000"))
MAX_REQUEST_TOKENS = int(os.getenv("MAX_REQUEST_TOKENS", "60000"))
MAX_MODEL_CALLS = int(os.getenv("MAX_MODEL_CALLS", "6"))
RECURSION_LIMIT = int(os.getenv("RECURSION_LIMIT", "16"))

CVE_RE = re.compile(r"CVE-\d{4}-\d{4,}", re.IGNORECASE)
TICKET_CLAIM_RE = re.compile(
    r"\bticket\b[^.]*?\b(?:was|has been|is now)\s+(?:created|opened|filed)\b", re.IGNORECASE)
NEGATION_RE = re.compile(r"\b(?:no|not|never|didn't|did not|wasn't|cannot|can't)\b", re.IGNORECASE)


def claims_ticket(text: str) -> bool:
    """True if any sentence asserts a ticket exists ("Ticket TCK-1 was created").
    A sentence with a negation ("No ticket was created") is not a claim. Deliberately simple:
    a regex guard is cheap and predictable, and its blind spots are listed in the notes."""
    return any(TICKET_CLAIM_RE.search(s) and not NEGATION_RE.search(s)
               for s in re.split(r"(?<=[.!?])\s+", text))

SYSTEM_PROMPT = (
    "You are a security analyst assistant for the CISA Known Exploited Vulnerabilities (KEV) "
    "catalog. Use the tools for every fact. If the tools do not contain the answer, say so. "
    "Only call create_ticket when the user explicitly asks for a ticket."
)


# ---------------------------------------------------------------- guards (middleware)

def _this_run(messages: list) -> list:
    """Messages since the latest HumanMessage: this request's own run."""
    for i in range(len(messages) - 1, -1, -1):
        if isinstance(messages[i], HumanMessage):
            return messages[i:]
    return messages


@before_model(can_jump_to=["end"])
def input_guard(state: AgentState, runtime) -> dict[str, Any] | None:
    """Reject a request before any model call: cheap, deterministic, and it saves tokens.

    Runs before EVERY model call, so it only inspects the newest human message, and only on
    the first model call of the run (when that message is the last one in the list).
    """
    last = state["messages"][-1]
    if not isinstance(last, HumanMessage):
        return None
    text = last.text.strip()
    reason = None
    if not text:
        reason = "The question is empty."
    elif len(text) > MAX_QUESTION_CHARS:
        reason = f"The question is longer than {MAX_QUESTION_CHARS} characters."
    if reason:
        return {"messages": [AIMessage(f"Request blocked by the input guard: {reason}")],
                "jump_to": "end"}
    return None


@before_model(can_jump_to=["end"])
def token_budget(state: AgentState, runtime) -> dict[str, Any] | None:
    """Stop the loop once this request has used MAX_REQUEST_TOKENS (from usage_metadata)."""
    used = sum((m.usage_metadata or {}).get("total_tokens", 0)
               for m in _this_run(state["messages"]) if isinstance(m, AIMessage))
    if used > MAX_REQUEST_TOKENS:
        return {"messages": [AIMessage(f"Stopped: this request used {used} tokens, over the "
                                       f"{MAX_REQUEST_TOKENS}-token limit.")],
                "jump_to": "end"}
    return None


@after_model
def output_check(state: AgentState, runtime) -> dict[str, Any] | None:
    """Block a final answer that CLAIMS a side effect this run did not perform.

    "Ticket created" with no CREATED/ALREADY_EXISTS create_ticket result in this run is a
    hallucinated action, the most dangerous kind. The full grounding check (every CVE ID,
    date and number) is the Phase 3 verify node, which you implement yourself.
    """
    last = state["messages"][-1]
    if not isinstance(last, AIMessage) or last.tool_calls or not claims_ticket(last.text):
        return None
    created = any(isinstance(m, ToolMessage) and m.name == "create_ticket"
                  and ('"CREATED"' in str(m.content) or '"ALREADY_EXISTS"' in str(m.content))
                  for m in _this_run(state["messages"]))
    if created:
        return None
    fixed = AIMessage("I did not create a ticket in this request, so I cannot confirm one exists.",
                      id=last.id, usage_metadata=last.usage_metadata)
    return {"messages": [fixed]}  # same id: add_messages REPLACES the unsafe answer


# ---------------------------------------------------------------- agent

def make_service_model(model_name: str | None = None):
    name = model_name or os.getenv("AGENT_MODEL", "anthropic:claude-haiku-5-5")
    if name == "fake":
        from kev_analyst.fake_model import FakeKevModel
        return FakeKevModel()
    return name  # build_agent passes strings to config.make_model (init_chat_model)


def make_checkpointer():
    """InMemorySaver by default (lost on restart). CHECKPOINT_DB=path keeps threads in SQLite
    across restarts on ONE machine; production with several replicas needs Postgres."""
    path = os.getenv("CHECKPOINT_DB")
    if path:
        from langgraph.checkpoint.sqlite import SqliteSaver
        return SqliteSaver(sqlite3.connect(path, check_same_thread=False))
    return InMemorySaver()


def build_service_agent(model=None, checkpointer=None):
    """create_agent + middleware. Uses agent_v1.build_agent so Phase 2 and the service share
    one construction path. (Phase 3's hand-built graph can replace this once it supports
    the same tools, checkpointer and interrupts.)"""
    return build_agent(
        model if model is not None else make_service_model(),
        tools=[*TOOLS, create_ticket],
        system_prompt=SYSTEM_PROMPT,
        middleware=[
            input_guard,
            token_budget,
            ModelCallLimitMiddleware(run_limit=MAX_MODEL_CALLS, exit_behavior="end"),
            output_check,
            HumanInTheLoopMiddleware(interrupt_on={
                "create_ticket": {"allowed_decisions": ["approve", "edit", "reject"],
                                  "description": "Creating a ticket is a side effect"},
            }),
        ],
        checkpointer=checkpointer if checkpointer is not None else make_checkpointer(),
    )


# ---------------------------------------------------------------- one request

@dataclass
class AskResult:
    status: str                      # "answered" | "pending_approval" | "blocked"
    answer: str
    thread_id: str
    trace_id: str
    cited_cve_ids: list[str]
    tool_calls: list[dict]
    pending: dict | None
    usage: dict = field(default_factory=dict)


def _usage(messages: list, model_name: str) -> dict:
    ai = [m for m in messages if isinstance(m, AIMessage)]
    inp = sum((m.usage_metadata or {}).get("input_tokens", 0) for m in ai)
    out = sum((m.usage_metadata or {}).get("output_tokens", 0) for m in ai)
    cost: float | None
    if model_name == "fake":
        cost = 0.0
    else:
        from kev_analyst.cost import price_usd
        try:
            cost = round(price_usd(model_name, inp, out), 6)
        except KeyError:
            cost = None  # unpriced (e.g. a local model): reported as unknown, never as a guess
    return {"input_tokens": inp, "output_tokens": out, "model_calls": len(ai), "cost_usd": cost}


def _result(agent, out: dict, thread_id: str, trace_id: str, model_name: str) -> AskResult:
    run = _this_run(out["messages"])
    calls = tool_calls(run)
    interrupts = out.get("__interrupt__") or []
    tool_text = " ".join(str(c["output"]) for c in calls if c["output"])
    answer = final_answer(run) if not interrupts else ""
    cited = sorted({c.upper() for c in CVE_RE.findall(answer) if c.upper() in tool_text.upper()})
    if interrupts:
        status = "pending_approval"
    elif answer.startswith(("Request blocked", "Stopped:")):
        status = "blocked"
    else:
        status = "answered"
    pending = interrupts[0].value if interrupts else None
    return AskResult(status, answer, thread_id, trace_id, cited, calls, pending,
                     _usage(run, model_name))


def _config(thread_id: str, run_id: uuid.UUID) -> dict:
    # run_id becomes the root run's id: with LANGSMITH_TRACING=true it is the LangSmith trace id
    return {"configurable": {"thread_id": thread_id}, "run_id": run_id,
            "recursion_limit": RECURSION_LIMIT}


def pending_action(agent, thread_id: str) -> dict | None:
    state = agent.get_state({"configurable": {"thread_id": thread_id}})
    for task in state.tasks:
        for intr in task.interrupts:
            return intr.value
    return None


def ask(agent, question: str, thread_id: str | None = None, model_name: str = "") -> AskResult:
    thread_id = thread_id or uuid.uuid4().hex
    run_id = uuid.uuid4()
    out = agent.invoke({"messages": [HumanMessage(question)]}, _config(thread_id, run_id))
    return _result(agent, out, thread_id, str(run_id), model_name)


def decide(agent, thread_id: str, decision: str, args: dict | None = None,
           message: str | None = None, model_name: str = "") -> AskResult:
    """Resume a paused create_ticket with the human's decision (approve / edit / reject)."""
    pending = pending_action(agent, thread_id)
    if pending is None:
        raise LookupError(f"No action is waiting for approval on thread {thread_id!r}.")
    action = pending["action_requests"][0]
    if decision == "approve":
        d: dict = {"type": "approve"}
    elif decision == "edit":
        d = {"type": "edit", "edited_action": {"name": action["name"],
                                               "args": {**action["args"], **(args or {})}}}
    elif decision == "reject":
        d = {"type": "reject", "message": message or "The reviewer rejected this ticket."}
    else:
        raise ValueError("decision must be approve, edit or reject")
    run_id = uuid.uuid4()
    out = agent.invoke(Command(resume={"decisions": [d]}), _config(thread_id, run_id))
    result = _result(agent, out, thread_id, str(run_id), model_name)
    if result.status == "answered":
        ticket_calls = [c for c in result.tool_calls if c["name"] == "create_ticket"]
        result.answer = after_decision_message(decision, ticket_calls[-1]["output"] if ticket_calls else None,
                                               message)
        result.cited_cve_ids = sorted({c.upper() for c in CVE_RE.findall(result.answer)})
    return result


def after_decision_message(decision: str, tool_output: str | None, reason: str | None = None) -> str:
    """The user-facing message after a human decision, composed from the TOOL RESULT, not by
    the model. Observed with qwen3:8b: after an approved, created ticket the model still wrote
    "This ticket requires human approval". After a side effect, what happened is a fact the
    code already knows, so the code states it; the model never gets to paraphrase it wrongly."""
    if decision == "reject" or tool_output is None:
        why = f" Reason: {reason}" if reason else ""
        return f"The ticket was not created: the request was rejected.{why}"
    raw = str(tool_output).rsplit("Tool response:", 1)[-1].strip()  # an EDIT prefixes a notice
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return f"The ticket was not created: the ticket tool returned an unreadable result ({raw[:120]})."
    status = data.get("status")
    if status == "CREATED":
        t = data["ticket"]
        edited = " with your edits" if decision == "edit" else ""
        return f"Ticket {t['id']} was created for {t['cve_id']}{edited}. Summary: {t.get('summary', '')}".strip()
    if status == "ALREADY_EXISTS":
        t = data["ticket"]
        return f"Ticket {t['id']} already existed for {t['cve_id']}; no duplicate was created."
    hint = data.get("hint") or data.get("error") or ""
    return f"The ticket was not created ({status}). {hint}".strip()
