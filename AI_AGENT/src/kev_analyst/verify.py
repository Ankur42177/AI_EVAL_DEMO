"""Phase 3: the verify node, a deterministic grounding check.

Implemented (was a [ME] exercise). What it taught: a check inside the graph can catch a
hallucinated fact BEFORE the user sees it, and the strictness of each rule is a design
decision (a CVE ID only in the question is not grounded; a number echoed from the question
is). Tests: tests/test_verify_me.py. The extraction is shared with the Phase 4 groundedness
grader (kev_analyst.claims.find_claims), so the in-graph check and the eval agree.

Why a code check and not an LLM check here: the facts we care about (CVE IDs, ISO dates,
counts) are exact strings and numbers that either occur in this run's tool outputs or don't.
Code checks them deterministically, for free, in microseconds, and can never be talked out of
its verdict. An LLM check is still needed for claims code cannot see, e.g. "this answer says
Ivanti was exploited by ransomware" when the tool said "Unknown" (a paraphrase, not a string).
"""

from __future__ import annotations

from langchain_core.messages import HumanMessage

from kev_analyst.claims import extract_cve_ids, extract_facts, find_claims, unsupported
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
    """Return every fact in `final` that THIS run's tool outputs do not support.

    Facts to check, in final.answer AND final.cited_cve_ids:
      * CVE IDs: normalise both sides first (upper-case; en/em dash -> "-"; see
        queries.normalize_cve_id). A CVE ID is grounded if it appears in `evidence`.
        A CVE ID that is only in the question is NOT grounded: the user may have asked
        about a fake one.
      * Dates: grounded if the date appears in `evidence`. ISO dates (YYYY-MM-DD) are taken as
        written; "April 14, 2023" / "14 April 2023" are normalised to ISO first, so a made-up
        date can't slip past just by being written in words (a gap seen in a real qwen3 run).
      * Other integers (counts such as "36" or "1,819"; ignore digit runs that are part of a
        CVE ID or a date; strip thousands separators): grounded if the same integer appears
        in `evidence` OR in `question` (echoing the question's "2024" is not a new claim).

    Returns the ungrounded values as they should be reported (normalised CVE IDs, dates as
    written or normalised to ISO, integers without separators), de-duplicated, in order of first appearance.
    An abstention (insufficient_evidence=True) with no facts returns [].
    """
    claims = find_claims(final.answer)  # natural-language dates count too
    # citations can only hold CVE IDs: don't read stray digits in them as counts
    claims += [("cve_ids", c) for c in extract_cve_ids(" ".join(final.cited_cve_ids))]
    ev, q = extract_facts(evidence), extract_facts(question)
    supported = {
        "cve_ids": set(ev["cve_ids"]),                  # NOT the question's: it may be a fake ID
        "dates": set(ev["dates"]),                      # a date must come from a tool
        "numbers": set(ev["numbers"]) | set(q["numbers"]),  # echoing "2024" is not a new claim
    }
    return unsupported(claims, supported)


def verify_node(state: AgentState) -> dict:
    """The graph node. Reads state["final"] and returns a PARTIAL state update.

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
    n = state.get("verify_attempts", 0)
    final = FinalAnswer.model_validate(state["final"])
    bad = find_ungrounded(final, evidence_text(state), last_question(state))
    if not bad:
        return {"verify_attempts": n + 1}
    if n == 0:
        feedback = (
            f"Your answer states facts that this run's tool outputs do not support: "
            f"{', '.join(bad)}. For each one, look it up with a tool or remove it from the "
            "answer. Then reply again with ONLY the JSON object."
        )
        return {"verify_attempts": 1, "final": None,
                "messages": [HumanMessage(feedback, name="verifier")]}
    return {"verify_attempts": n + 1,
            "final": FinalAnswer(answer=ABSTENTION_TEXT, cited_cve_ids=[], evidence=[],
                                 insufficient_evidence=True).model_dump()}
