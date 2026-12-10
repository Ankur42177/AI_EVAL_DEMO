"""[ME] Phase 3: the verify node, a deterministic grounding check.

This file is YOUR exercise. The signatures, contracts and tests are written; the bodies are
not. Make the tests pass:

    uv run pytest -m me tests/test_verify_me.py -v

Until then the graph runs with with_verify=False (or with an injected stand-in verify).

Why a code check and not an LLM check here: the facts we care about (CVE IDs, ISO dates,
counts) are exact strings and numbers that either occur in this run's tool outputs or don't.
Code checks them deterministically, for free, in microseconds, and can never be talked out of
its verdict. An LLM check is still needed for claims code cannot see, e.g. "this answer says
Ivanti was exploited by ransomware" when the tool said "Unknown" (a paraphrase, not a string).
"""

from __future__ import annotations

from langchain_core.messages import HumanMessage

from kev_analyst.state import AgentState, FinalAnswer

ABSTENTION_TEXT = (
    "I can't give a verified answer: the KEV tools did not return evidence for every fact "
    "I would need to state."
)


def evidence_text(state: AgentState) -> str:
    """All of THIS run's tool outputs joined into one string (given; not part of the exercise)."""
    return "\n".join(str(e.get("output", "")) for e in state.get("tool_evidence") or [])


def last_question(state: AgentState) -> str:
    """Text of the most recent user message (given; not part of the exercise)."""
    for m in reversed(state.get("messages") or []):
        # the graph's own nudges (verifier feedback, format repair) are HumanMessages too
        if isinstance(m, HumanMessage) and getattr(m, "name", None) not in ("verifier", "format_repair"):
            return m.text
    return ""


def find_ungrounded(final: FinalAnswer, evidence: str, question: str = "") -> list[str]:
    """[ME] Return every fact in `final` that THIS run's tool outputs do not support.

    Facts to check, in final.answer AND final.cited_cve_ids:
      * CVE IDs: normalise both sides first (upper-case; en/em dash -> "-"; see
        queries.normalize_cve_id). A CVE ID is grounded if it appears in `evidence`.
        A CVE ID that is only in the question is NOT grounded: the user may have asked
        about a fake one.
      * ISO dates (YYYY-MM-DD): grounded if the exact string appears in `evidence`.
      * Other integers (counts such as "36" or "1,819"; ignore digit runs that are part of a
        CVE ID or a date; strip thousands separators): grounded if the same integer appears
        in `evidence` OR in `question` (echoing the question's "2024" is not a new claim).

    Returns the ungrounded values as they should be reported (normalised CVE IDs, dates as
    written, integers without separators), de-duplicated, in order of first appearance.
    An abstention (insufficient_evidence=True) with no facts returns [].
    """
    raise NotImplementedError("[ME] implement find_ungrounded")


def verify_node(state: AgentState) -> dict:
    """[ME] The graph node. Reads state["final"] and returns a PARTIAL state update.

    Contract (the graph's routing depends on it: final=None means "go back to the agent"):
      * Grounded (find_ungrounded returns []):
            {"verify_attempts": n + 1}                       -> graph ends, final kept
      * First failure (n == 0):
            {"verify_attempts": 1,
             "final": None,
             "messages": [HumanMessage(feedback, name="verifier")]}   -> back to the agent
        The feedback must name EVERY ungrounded value and tell the model to look it up with
        a tool or remove it.
      * Second failure (n >= 1):
            {"verify_attempts": n + 1,
             "final": FinalAnswer(answer=ABSTENTION_TEXT, cited_cve_ids=[], evidence=[],
                                  insufficient_evidence=True).model_dump()}  -> graph ends

    where n = state.get("verify_attempts", 0). Use evidence_text(state) and
    last_question(state) for the evidence and the question.
    """
    raise NotImplementedError("[ME] implement verify_node")
