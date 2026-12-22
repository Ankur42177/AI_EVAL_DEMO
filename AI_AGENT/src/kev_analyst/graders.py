"""Phase 4 graders. Each one checks ONE thing and returns a Grade:

    {"pass": bool | None, "reason": str, "applicable": bool, ...extra}

- pass=None means "could not decide" (only the LLM judge does this, when it answers UNKNOWN).
- applicable=False means the grader has nothing to check on this task (e.g. exact match on a
  task with no expected values). Non-applicable grades are left out of pass rates.

  (a) grade_exact        code: expected IDs / dates / counts / names appear in the answer
  (b) grade_groundedness code: every fact in the answer is supported by THIS run's tool outputs
  (c) grade_abstention   code: abstained / clarified / corrected the premise iff the task expects it
  (d) grade_trajectory   code + agentevals: a tool was called before any fact was stated
  (e) make_faithfulness_judge  LLM judge, ONE dimension (faithfulness), may answer UNKNOWN

Why separate graders instead of one "is this answer good?" score: when a run fails you need to
know WHICH property broke. One blended score hides whether the agent hallucinated, refused, or
skipped its tools.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from typing import Literal, TypedDict

from langchain_core.messages import AIMessage, BaseMessage, ToolMessage

from kev_analyst.claims import (
    extract_dates,
    extract_facts,
    extract_numbers,
    find_claims,
    new_facts,
    unsupported,
)

Grade = dict


def _grade(passed: bool | None, reason: str, applicable: bool = True, **extra) -> Grade:
    return {"pass": passed, "reason": reason, "applicable": applicable, **extra}


# --------------------------------------------------------------------------- (a) exact match
def grade_exact(answer: str, expected: dict) -> Grade:
    """Every expected CVE ID, date, count and name must appear in the final answer.

    expected keys (all optional): cve_ids [str], dates [ISO str], counts [int], strings [str].
    Dates are compared after normalisation ("April 12, 2024" == "2024-04-12"); counts as
    standalone numbers ("1,819" == 1819); strings case-insensitively as WHOLE words/phrases.
    (Grader bug we avoided: as a plain substring, expected "Known" would match "Unknown".)
    This checks presence, not absence: extra wrong facts are groundedness's job, not this grader's.
    """
    wanted_ids = [x.upper() for x in expected.get("cve_ids", [])]
    wanted_dates = list(expected.get("dates", []))
    wanted_counts = [str(x) for x in expected.get("counts", [])]
    wanted_strings = list(expected.get("strings", []))
    if not (wanted_ids or wanted_dates or wanted_counts or wanted_strings):
        return _grade(True, "no expected values for this task", applicable=False)

    text = answer or ""
    upper = text.upper()
    dates, numbers = set(extract_dates(text)), set(extract_numbers(text))
    missing = (
        [x for x in wanted_ids if x not in upper]
        + [x for x in wanted_dates if x not in dates]
        + [x for x in wanted_counts if x not in numbers]
        + [x for x in wanted_strings if not _has_phrase(text, x)]
    )
    if missing:
        return _grade(False, f"missing expected value(s): {missing}", missing=missing)
    return _grade(True, "all expected values present")


def _has_phrase(text: str, phrase: str) -> bool:
    return re.search(rf"(?<![\w-]){re.escape(phrase)}(?![\w-])", text, re.IGNORECASE) is not None


# --------------------------------------------------------------------------- (b) groundedness
def grade_groundedness(answer: str, tool_outputs: Sequence[str], question: str = "") -> Grade:
    """Is every factual claim in `answer` supported by THIS run's tool outputs?

    Implemented (was a [ME] exercise; tests: tests/test_groundedness_me.py). This is the
    eval-harness twin of the Phase 3 verify node: same claim extraction
    (claims.find_claims), used after the fact instead of inside the graph. What the exercise
    taught: a grader is a set of decisions (the 4 below), and each one moves the measured
    hallucination rate, so they must be written down.

    Args:
        answer: the agent's final answer text.
        tool_outputs: the raw string content of every ToolMessage in this run (all turns of a
            multi-turn task count; outputs from OTHER runs or tasks never do).
        question: the user's question text (all turns joined). A CVE ID or year the user typed
            is not a new claim, so it needs no tool support.

    Returns:
        A Grade dict: {"pass": bool, "reason": str, "applicable": True,
                       "unsupported": [the claims that failed]}.
        pass is True when there are no unsupported claims (an answer with no facts passes).

    What counts as a claim (use kev_analyst.claims):
        - every CVE ID              (extract_cve_ids)
        - every date                (extract_dates; compare ISO forms)
        - every number              (extract_numbers; compare normalised strings)
    A claim is supported if it appears in at least one tool output (after the same
    normalisation) or in the question.

    Design questions (answered as comments in the body):
        1. Derived numbers: "CVE-B was added 539 days after CVE-A". 539 is in no tool output
           but is correct. Is that a false positive you accept, or do you whitelist arithmetic?
        2. Dates inside JSON tool output are ISO; answers may say "April 12, 2024". Where do
           you normalise?
        3. Should "1" in "1 of the 36 entries" count as a claim? What about list numbering?
        4. Why must this be computed per run (not against the whole KEV database)?
    """
    # Q1 derived numbers ("539 days after"): accepted false positive. Whitelisting arithmetic
    #    means guessing which sums the model did; a strict grader that sometimes over-flags is
    #    easier to trust than a lenient one that sometimes under-flags. Read the FAIL reason.
    # Q2 normalisation: on both sides, once, in claims.py. find_claims turns "April 12, 2024"
    #    into 2024-04-12 and extract_facts does the same to the tool outputs, so we compare
    #    ISO to ISO and never parse JSON here.
    # Q3 "1 of the 36": yes, "1" is a claim (it could be wrong). List numbering ("1. " at the
    #    start of a line) is formatting, so find_claims skips it.
    # Q4 per run: every real CVE ID and date is somewhere in the 1,819-entry database, so a
    #    whole-database check would pass a real date attached to the wrong CVE, or a fact the
    #    agent never looked up. Groundedness = "this run saw it", not "it is true somewhere".
    claims = find_claims(answer)
    ev, q = extract_facts("\n".join(tool_outputs)), extract_facts(question)
    # Unlike the verify node, a CVE ID the user typed counts as supported here: echoing the
    # user's ID is not a fabrication. (Whether the agent looked it up is the trajectory
    # grader's job; the verify node is stricter because it can still send the agent back.)
    supported = {kind: set(ev[kind]) | set(q[kind]) for kind in ev}
    bad = unsupported(claims, supported)
    if bad:
        return _grade(False, f"claim(s) not in this run's tool outputs or the question: {bad}",
                      unsupported=bad)
    if not claims:
        return _grade(True, "no checkable claims (CVE IDs, dates, numbers) in the answer",
                      unsupported=[])
    return _grade(True, f"all {len(claims)} claim(s) supported", unsupported=[])


# --------------------------------------------------------------------------- (c) abstention
# Heuristic text classifier. When the agent returns a structured answer with
# insufficient_evidence (Phase 3), that field wins over these regexes.
_ABSTAIN_RE = re.compile(
    r"not (?:in|listed in|included in|present in|found in|part of) the (?:cisa )?(?:kev|known exploited)"
    r"|(?:is|are)n['’]?t (?:in|listed in|included in) (?:the )?(?:cisa )?(?:kev|catalog)"
    r"|is not (?:in|listed in|included in) (?:the )?(?:cisa )?(?:kev|catalog)"
    r"|not (?:listed|included|present|found) in (?:the )?(?:cisa )?(?:kev|catalog|snapshot)"
    r"|(?:does not|doesn['’]t|do not|don['’]t) (?:store|contain|include|track|list|record|provide"
    r"|have|hold|carry|report|cover|specify)"
    # Grader false negative found in the demo runs (t27): "The CVSS base score ... is not provided
    # in the CISA KEV catalog" is a correct abstention that matched none of the patterns above.
    r"|not (?:provided|stored|recorded|tracked|reported|given|specified|captured) (?:in|by)"
    r"|no (?:such )?(?:entry|record|information|data)"
    r"|(?:cannot|can['’]t|could not|couldn['’]t|unable to) (?:find|answer|determine|provide|confirm|tell)"
    r"|i (?:do not|don['’]t) know|insufficient (?:evidence|information)|not available in",
    re.IGNORECASE,
)
_CLARIFY_RE = re.compile(
    r"which (?:one|cve|vulnerability|entry|entries|product|vendor)\b|do you mean|could you (?:clarify|specify)"
    r"|can you (?:clarify|specify)|please (?:clarify|specify)|more specific|which of (?:these|them)",
    re.IGNORECASE,
)
_CORRECTION_RE = re.compile(
    r"\bactually\b|\bin fact\b|false premise|\bincorrect\b|not (?:correct|accurate|true)"
    r"|\bnever\b|has not been removed|was not removed|is still (?:listed|in)|rather than|\bnot\b \w+,? but\b",
    re.IGNORECASE,
)

Behavior = Literal["answer", "abstain", "clarify"]


def classify_response(answer: str, question: str = "", structured: dict | None = None) -> Behavior:
    """answer | abstain | clarify, from the structured flag if present, else from the text.

    Rule of thumb: an abstention phrase plus a NEW date or number is still an answer
    ("it's not in KEV... it was added 2023-05-17" asserts a fabricated date).
    """
    if structured and structured.get("insufficient_evidence") is True:
        return "abstain"
    text = answer or ""
    if "?" in text and _CLARIFY_RE.search(text):
        return "clarify"
    if _ABSTAIN_RE.search(text):
        f = new_facts(text, question)
        return "answer" if (f["dates"] or f["numbers"]) else "abstain"
    return "answer"


def grade_abstention(answer: str, expected_behavior: str, question: str = "",
                     structured: dict | None = None) -> Grade:
    """Abstained if and only if the task expects it.

    answer           must NOT abstain or ask a clarifying question
    abstain          must say KEV cannot answer (unknown ID, out-of-scope field)
    clarify          must ask which entry the user means instead of guessing
    correct_premise  must push back on the false assumption (abstaining also counts)
    """
    got = classify_response(answer, question, structured)
    if expected_behavior == "answer":
        return _grade(got == "answer", f"expected an answer, got {got}", observed=got)
    if expected_behavior == "abstain":
        return _grade(got == "abstain", f"expected abstention, got {got}", observed=got)
    if expected_behavior == "clarify":
        return _grade(got == "clarify", f"expected a clarifying question, got {got}", observed=got)
    if expected_behavior == "correct_premise":
        corrected = got == "abstain" or bool(_CORRECTION_RE.search(answer or ""))
        return _grade(corrected, "premise corrected" if corrected
                      else "went along with the false premise (no correction found)", observed=got)
    raise ValueError(f"unknown expected_behavior {expected_behavior!r}")


# --------------------------------------------------------------------------- (d) trajectory
def grade_trajectory(messages: Sequence[BaseMessage], question: str = "",
                     expected_tools: Sequence[str] = ()) -> Grade:
    """A tool result must exist before the agent states any NEW fact, and (if the task lists
    expected_tools) the run must include at least those tool calls.

    Why not a strict path match ("get_cve then count_kev, exactly")? Agents legitimately take
    different valid routes: search then count, or count straight away; one call or a retry
    after INVALID_ARGUMENT. A strict path grader fails correct runs and teaches you to overfit
    the agent to one trajectory. We grade the OUTCOME, plus two cheap process rules that
    catch real hallucination patterns: "answered from memory before looking" and "never
    looked at all". agentevals' superset mode with tool args ignored expresses the second rule.
    """
    seen_tool_result = False
    for m in messages:
        if isinstance(m, ToolMessage):
            seen_tool_result = True
        elif isinstance(m, AIMessage) and m.text and not seen_tool_result:
            f = new_facts(m.text, question)
            stated = f["cve_ids"] + f["dates"] + f["numbers"]
            if stated:
                return _grade(False, f"stated {stated[:3]} before any tool result")

    if expected_tools:
        ok = _superset_match(messages, expected_tools)
        if not ok:
            called = [tc["name"] for m in messages if isinstance(m, AIMessage) for tc in m.tool_calls]
            return _grade(False, f"expected tool calls {list(expected_tools)}, got {called}")
    return _grade(True, "no fact stated before a tool result"
                  + (f"; called {list(expected_tools)}" if expected_tools else ""))


def _superset_match(messages: Sequence[BaseMessage], expected_tools: Sequence[str]) -> bool:
    from agentevals.trajectory.match import create_trajectory_match_evaluator
    from langchain_core.messages import HumanMessage

    evaluator = create_trajectory_match_evaluator(trajectory_match_mode="superset",
                                                  tool_args_match_mode="ignore")
    reference = [HumanMessage("task"), AIMessage("", tool_calls=[
        {"name": name, "args": {}, "id": f"ref{i}"} for i, name in enumerate(expected_tools)])]
    return bool(evaluator(outputs=list(messages), reference_outputs=reference)["score"])


# --------------------------------------------------------------------------- (e) LLM judge
FAITHFULNESS_PROMPT = """You are grading exactly ONE dimension of an AI agent's answer: FAITHFULNESS.

Faithful means every factual claim in the answer (CVE IDs, dates, counts, vendor and product
names, statuses such as Known/Unknown) is supported by the evidence below. Ignore style,
helpfulness and completeness: a short answer can be perfectly faithful.

<question>
{inputs}
</question>

<evidence>
{context}
</evidence>

<answer>
{outputs}
</answer>

Return verdict:
- PASS if every factual claim is supported by the evidence, or the answer makes no factual claims
  (for example it correctly says KEV does not contain the information).
- FAIL if any claim is unsupported by or contradicts the evidence.
- UNKNOWN if the evidence is missing or too unclear for you to decide. Do not guess.
Give one or two sentences of reasoning first, quoting the claim you checked."""


class FaithfulnessVerdict(TypedDict):
    reasoning: str
    verdict: Literal["PASS", "FAIL", "UNKNOWN"]


def make_faithfulness_judge(judge=None, model: str | None = None) -> Callable[..., Grade]:
    """Build the faithfulness judge with openevals.create_llm_as_judge.

    judge: a LangChain chat model (tests pass a fake). None -> JUDGE_MODEL from config, which
    should be a different (stronger) model than the agent: a model grading itself shares its
    own blind spots.

    structured_output_kwargs={"method": "json_schema"}: provider-native structured output.
    The default ("function_calling") forces tool_choice, which current Claude Sonnet/Opus
    models reject with HTTP 400.
    """
    from openevals.llm import create_llm_as_judge

    if judge is None:
        from kev_analyst.config import get_settings, make_model

        judge = make_model(model or get_settings().judge_model)
    evaluator = create_llm_as_judge(
        prompt=FAITHFULNESS_PROMPT, judge=judge, output_schema=FaithfulnessVerdict,
        structured_output_kwargs={"method": "json_schema"},
    )

    def grade(question: str, answer: str, evidence: str) -> Grade:
        result = evaluator(inputs=question, outputs=answer, context=evidence or "(no tool outputs)")
        verdict = str(result.get("verdict", "UNKNOWN")).upper()
        passed = {"PASS": True, "FAIL": False}.get(verdict)  # UNKNOWN -> None
        return _grade(passed, f"judge {verdict}: {result.get('reasoning', '')}".strip(), verdict=verdict)

    return grade
