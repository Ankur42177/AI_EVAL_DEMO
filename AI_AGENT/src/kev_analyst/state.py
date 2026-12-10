"""Phase 3: the typed state that flows through the hand-built graph.

Every node receives the whole state and returns a PARTIAL update (a dict with only the keys
it changes). Each key's reducer decides how an update is merged into the current value:
no reducer means "replace"; add_messages means "append, or replace a message with the
same id".
"""

from __future__ import annotations

from typing import Annotated, Any, TypedDict

from langchain_core.messages import AnyMessage
from langgraph.graph.message import add_messages
from pydantic import BaseModel, Field

RESET = "__reset__"


def evidence_reducer(left: list[dict] | None, right: list[dict] | str | None) -> list[dict]:
    """Append tool outputs; the special value RESET clears the list.

    Why a custom reducer: with a plain append reducer (operator.add) a key can only grow, so
    on a multi-turn thread question 2 would inherit question 1's tool outputs, and the verify
    node would accept a fact that THIS run never looked up. The start_run node sends RESET.
    """
    if right == RESET:
        return []
    return (left or []) + (right or [])


class FinalAnswer(BaseModel):
    """The structured final answer every run must end with."""

    answer: str = Field(description="The answer for the user, in plain prose.")
    cited_cve_ids: list[str] = Field(default_factory=list,
                                     description="Every CVE ID the answer relies on.")
    evidence: list[str] = Field(default_factory=list,
                                description="Short facts copied from tool outputs that support the answer.")
    insufficient_evidence: bool = Field(
        default=False,
        description="True when the tools did not return enough to answer (an explicit abstention).")


class AgentState(TypedDict, total=False):
    # The conversation. Persisted by the checkpointer, so it spans turns on one thread_id.
    messages: Annotated[list[AnyMessage], add_messages]

    # THIS run's tool outputs: [{"tool", "args", "tool_call_id", "output"}]. Reset at the
    # start of every run (see evidence_reducer). The verify node grounds answers against this,
    # not against the whole message history.
    tool_evidence: Annotated[list[dict], evidence_reducer]

    # How many times verify has run in this run: the first failure loops back with feedback,
    # the second produces an abstention. Without a counter the graph could loop forever.
    verify_attempts: int

    # How many times we asked the model to fix an unparseable final answer (max 1).
    repair_attempts: int

    # The parsed FinalAnswer as a dict (dicts serialize cleanly in any checkpointer).
    # None while the run is still working, or after verify sends the agent back.
    final: dict[str, Any] | None
