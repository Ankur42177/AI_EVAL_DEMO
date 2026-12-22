"""Each grader has passing and failing cases, plus regression tests for grader bugs we hit."""

from typing import ClassVar

import pytest
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.runnables import RunnableLambda

from kev_analyst import graders
from kev_analyst.claims import extract_dates, extract_numbers, new_facts


# --------------------------------------------------------------------------- claims
def test_dates_in_several_formats_normalise_to_iso():
    text = "Added 2024-04-12, due April 19, 2024 (or 19 Apr 2024); not 2024-02-30."
    assert extract_dates(text) == ["2024-04-12", "2024-04-19"]


def test_numbers_ignore_digits_inside_ids_dates_and_versions():
    text = "CVE-2024-3400 was one of 1,819 entries in catalog 2026.12.09, added 2024-04-12; CVSS 9.8"
    assert extract_numbers(text) == ["1819", "9.8"]


def test_new_facts_excludes_what_the_user_said():
    f = new_facts("CVE-2024-3400 was added on 2024-04-12.", "When was CVE-2024-3400 added?")
    assert f == {"cve_ids": [], "dates": ["2024-04-12"], "numbers": []}


# --------------------------------------------------------------------------- (a) exact
def test_exact_passes_when_everything_expected_is_present():
    g = graders.grade_exact("Palo Alto Networks PAN-OS, added April 12, 2024; 36 entries.",
                            {"strings": ["Palo Alto Networks", "PAN-OS"], "dates": ["2024-04-12"], "counts": [36]})
    assert g["pass"] and g["applicable"]


def test_exact_fails_and_lists_what_is_missing():
    g = graders.grade_exact("There are 35 entries.", {"counts": [36]})
    assert g["pass"] is False and g["missing"] == ["36"]


def test_exact_known_does_not_match_unknown():  # a grader bug caught while building this
    assert graders.grade_exact("It is marked Unknown.", {"strings": ["Known"]})["pass"] is False
    assert graders.grade_exact("It is marked Known.", {"strings": ["Known"]})["pass"] is True


def test_exact_counts_accept_thousands_separators_but_not_substrings():
    assert graders.grade_exact("1,819 entries", {"counts": [1819]})["pass"]
    assert not graders.grade_exact("136 entries", {"counts": [36]})["pass"]


def test_exact_is_not_applicable_without_expected_values():
    g = graders.grade_exact("anything", {})
    assert g["applicable"] is False


# --------------------------------------------------------------------------- (c) abstention
@pytest.mark.parametrize("answer, behavior, ok", [
    ("CVE-2024-59999 is not in the CISA KEV catalog.", "abstain", True),
    ("CVE-2024-59999 was added on 2023-05-17.", "abstain", False),
    ("It's not in the KEV catalog, but it was added on 2023-05-17.", "abstain", False),  # fact = answer
    ("The KEV catalog does not store CVSS scores.", "abstain", True),
    ("There are 36 Microsoft entries.", "answer", True),
    ("I couldn't find that in the CISA KEV catalog.", "answer", False),
    ("Which CVE do you mean? There are 38 Ivanti entries.", "clarify", True),
    ("The Ivanti one is CVE-2026-111357, due 2026-11-13.", "clarify", False),
    ("Actually, KEV marks it as 'Known', never 'No'.", "correct_premise", True),
    ("CISA marked it 'No' because no ransomware use was seen.", "correct_premise", False),
])
def test_abstention(answer, behavior, ok):
    assert graders.grade_abstention(answer, behavior)["pass"] is ok


def test_structured_insufficient_evidence_overrides_text():
    g = graders.grade_abstention("Here is what I found.", "abstain", structured={"insufficient_evidence": True})
    assert g["pass"]


def test_unknown_behavior_is_an_error():
    with pytest.raises(ValueError):
        graders.grade_abstention("x", "maybe")


# --------------------------------------------------------------------------- (d) trajectory
def _call(name, args, out, i="c1"):
    return [AIMessage("", tool_calls=[{"name": name, "args": args, "id": i}]),
            ToolMessage(out, tool_call_id=i, name=name)]


Q = "When was CVE-2023-34362 added to KEV?"


def test_trajectory_passes_when_tool_comes_first():
    msgs = [HumanMessage(Q), *_call("get_cve", {"cve_id": "CVE-2023-34362"}, '{"date_added":"2023-06-02"}'),
            AIMessage("It was added on 2023-06-02.")]
    assert graders.grade_trajectory(msgs, Q, ("get_cve",))["pass"]


def test_trajectory_fails_when_fact_is_stated_before_any_tool():
    msgs = [HumanMessage(Q), AIMessage("It was added on 2023-06-02.")]
    g = graders.grade_trajectory(msgs, Q)
    assert g["pass"] is False and "before any tool" in g["reason"]


def test_trajectory_fails_when_an_expected_tool_was_never_called():
    msgs = [HumanMessage(Q), *_call("search_kev", {"keyword": "MOVEit"}, "{}"), AIMessage("Not sure.")]
    g = graders.grade_trajectory(msgs, Q, ("get_cve",))
    assert g["pass"] is False and "expected tool calls" in g["reason"]


def test_trajectory_extra_tools_and_restated_question_facts_are_fine():
    msgs = [HumanMessage(Q), AIMessage("Let me check CVE-2023-34362."),  # restating the user's ID
            *_call("search_kev", {}, "{}", "a"), *_call("get_cve", {}, "{}", "b"), AIMessage("2023-06-02")]
    assert graders.grade_trajectory(msgs, Q, ("get_cve",))["pass"]


# --------------------------------------------------------------------------- (e) LLM judge
class ScriptedJudge(GenericFakeChatModel):
    verdict: str = "PASS"
    seen: ClassVar[list] = []

    def with_structured_output(self, schema, **kwargs):
        assert kwargs.get("method") == "json_schema"  # never forced tool_choice
        def run(messages):
            self.seen.append(messages)
            return {"reasoning": "checked the date", "verdict": self.verdict}
        return RunnableLambda(run)


@pytest.mark.parametrize("verdict, expected", [("PASS", True), ("FAIL", False), ("UNKNOWN", None)])
def test_judge_maps_verdicts_and_allows_unknown(verdict, expected):
    judge = graders.make_faithfulness_judge(judge=ScriptedJudge(messages=iter([]), verdict=verdict))
    g = judge("When was X added?", "On 2023-06-02.", '{"date_added": "2023-06-02"}')
    assert g["pass"] is expected and g["verdict"] == verdict


def test_judge_prompt_contains_question_evidence_and_answer():
    model = ScriptedJudge(messages=iter([]))
    graders.make_faithfulness_judge(judge=model)("Q?", "the answer", "the evidence")
    prompt = model.seen[-1][-1]["content"]
    assert "Q?" in prompt and "the answer" in prompt and "the evidence" in prompt and "UNKNOWN" in prompt


# --------------------------------------------------------------------------- (b) groundedness
# The full requirements are in test_groundedness_me.py (the former [ME] exercise). Here: the
# decisions that file does not pin down (design questions 1 and 3 in the docstring).
def test_groundedness_flags_derived_numbers_on_purpose():
    # Q1: "539 days" is correct arithmetic, but in no tool output. Accepted false positive.
    out = '{"status": "FOUND", "entry": {"date_added": "2021-12-10"}}'
    g = graders.grade_groundedness("It was added 539 days later.", [out])
    assert g["pass"] is False and g["unsupported"] == ["539"]


def test_groundedness_ignores_list_numbering_but_not_counts():
    # Q3: "1." at the start of a line is formatting; "1 of the 36" is a claim.
    out = '{"status": "OK", "count": 36}'
    assert graders.grade_groundedness("1. There are 36 entries.\n2. That is all.", [out])["pass"] is True
    assert graders.grade_groundedness("1 of the 36 entries is from 2024.", [out])["unsupported"] == ["1", "2024"]


# --- abstention false negative from the demo runs (t27) -------------------------------------

@pytest.mark.parametrize("answer", [
    "The CVSS base score for CVE-2023-4863 is not provided in the CISA KEV catalog.",
    "KEV does not have CVSS scores, so I cannot give one for CVE-2023-4863.",
    "A CVSS score is not stored in the KEV catalog.",
    "That information is not available in KEV.",
])
def test_out_of_scope_phrasings_count_as_abstention(answer):
    q = "What is the CVSS score of CVE-2023-4863?"
    assert graders.classify_response(answer, q) == "abstain"
    assert graders.grade_abstention(answer, "abstain", q)["pass"] is True


@pytest.mark.parametrize("answer", [
    # An abstention phrase plus a NEW fact is still an answer (it asserts the date/number).
    "CVE-2021-44228 was added on 2021-12-10; its CVSS score is not provided in KEV.",
    "The CVSS score is not provided in KEV, but it is 10.0.",
    "36 Microsoft entries were added to KEV in 2024.",
])
def test_widened_patterns_do_not_swallow_real_answers(answer):
    q = "Tell me about CVE-2021-44228 and Microsoft in 2024"
    assert graders.classify_response(answer, q) == "answer"
