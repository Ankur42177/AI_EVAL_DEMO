"""A deterministic, rule-based stand-in for an LLM, used when AGENT_MODEL=fake.

It lets the whole service (FastAPI -> agent loop -> tools -> human approval -> Spring
gateway) run offline with no API key. It is NOT smart: it pattern-matches the question,
asks for one tool, then phrases the tool result. That is enough to exercise every wire.

Rules, looking at the newest message:
  HumanMessage mentioning "ticket" + a CVE ID   -> call create_ticket
  HumanMessage with a CVE ID                     -> call get_cve
  HumanMessage "how many <Vendor> ... in <year>" -> call count_kev
  anything else                                  -> abstain politely
  ToolMessage                                    -> turn the tool's JSON into one sentence
"""

from __future__ import annotations

import json
import re
import uuid
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult

CVE_RE = re.compile(r"CVE-\d{4}-\d{4,}", re.IGNORECASE)
HOW_MANY_RE = re.compile(r"how many\s+([A-Z][\w.&-]*)", re.IGNORECASE)
YEAR_RE = re.compile(r"\bin\s+(20\d{2})\b")

FAKE_USAGE = {"input_tokens": 50, "output_tokens": 20, "total_tokens": 70}


def _call(name: str, args: dict, n: int) -> AIMessage:
    # Unique ids, like a real provider's (toolu_...). create_ticket uses the id as its
    # idempotency key, so a reused id would wrongly look like a retry of an old request.
    call_id = f"fake-{name}-{n}-{uuid.uuid4().hex[:12]}"
    return AIMessage("", tool_calls=[{"name": name, "args": args, "id": call_id}],
                     usage_metadata=FAKE_USAGE)


def _plan(question: str, n: int) -> AIMessage:
    cve = CVE_RE.search(question)
    if cve and "ticket" in question.lower():
        summary = f"Track remediation of {cve.group(0).upper()} (requested via KEV Analyst)."
        return _call("create_ticket", {"cve_id": cve.group(0).upper(), "summary": summary}, n)
    if cve:
        return _call("get_cve", {"cve_id": cve.group(0).upper()}, n)
    many = HOW_MANY_RE.search(question)
    if many:
        args: dict[str, Any] = {"vendor": many.group(1)}
        year = YEAR_RE.search(question)
        if year:
            args |= {"added_after": f"{year.group(1)}-01-01", "added_before": f"{year.group(1)}-12-31"}
        return _call("count_kev", args, n)
    return AIMessage("I can only answer questions about the CISA KEV catalog, and I could not "
                     "find a CVE ID or a count question in your message.", usage_metadata=FAKE_USAGE)


def _phrase(tool: ToolMessage) -> str:
    # After a human EDIT, the middleware prefixes a notice and puts the JSON after "Tool response:".
    raw = str(tool.content).rsplit("Tool response:", 1)[-1].strip()
    try:
        data = json.loads(raw)
    except (TypeError, json.JSONDecodeError):
        return f"The tool did not run: {tool.content}"
    status = data.get("status")
    if status == "FOUND":
        e = data["entry"]
        return (f"{e['cve_id']} ({e['vendor']} {e['product']}) was added to the KEV catalog "
                f"on {e['date_added']}.")
    if status == "NOT_FOUND":
        return f"{data['cve_id']} is not in the KEV catalog snapshot."
    if status == "OK" and "count" in data:
        return f"There are {data['count']} matching KEV entries."
    if status in ("CREATED", "ALREADY_EXISTS"):
        return f"Ticket {data['ticket']['id']} was created for {data['ticket']['cve_id']}."
    return f"The tool returned {status}: {data.get('hint') or data.get('error') or ''}".strip()


class FakeKevModel(BaseChatModel):
    """Rule-based chat model. bind_tools returns self: it already knows the tool names."""

    @property
    def _llm_type(self) -> str:
        return "fake-kev"

    def bind_tools(self, tools, **kwargs):
        return self

    def _generate(self, messages: list[BaseMessage], stop=None, run_manager=None, **kwargs) -> ChatResult:
        last = messages[-1]
        n = sum(isinstance(m, AIMessage) for m in messages)
        if isinstance(last, ToolMessage):
            # A rejected human approval comes back as a ToolMessage with status="error".
            if getattr(last, "status", None) == "error" or "reject" in str(last.content).lower():
                msg = AIMessage("Understood: the ticket was not created.", usage_metadata=FAKE_USAGE)
            else:
                msg = AIMessage(_phrase(last), usage_metadata=FAKE_USAGE)
        else:
            question = next((m.text for m in reversed(messages) if isinstance(m, HumanMessage)), "")
            msg = _plan(question, n)
        return ChatResult(generations=[ChatGeneration(message=msg)])
