"""Tests for the verify node (src/kev_analyst/verify.py; implemented, was a [ME] exercise).

They run in every `uv run pytest`, CI included. Only these:

    uv run pytest -m me tests/test_verify_me.py -v

Read each test as a requirement. If you disagree with one, say why in LEARNING.md before
changing it: graders and checks encode decisions, and decisions should be written down.
"""

import json

import pytest
from langchain_core.messages import AIMessage, HumanMessage

from kev_analyst.graph import ask, build_graph
from kev_analyst.state import FinalAnswer
from kev_analyst.tools import count_kev, get_cve
from kev_analyst.verify import ABSTENTION_TEXT, find_ungrounded, verify_node

pytestmark = pytest.mark.me

# Real tool outputs from the snapshot: the evidence a run would have seen.
LOG4SHELL = get_cve.invoke({"cve_id": "CVE-2021-44228"})          # FOUND, date_added 2021-12-10
FAKE = get_cve.invoke({"cve_id": "CVE-2099-12345"})               # NOT_FOUND
MS_2024 = count_kev.invoke({"vendor": "Microsoft", "added_after": "2024-01-01",
                            "added_before": "2024-12-31"})       # count 36
TOTAL = count_kev.invoke({})                                      # count 1819


def fa(answer, cves=(), insufficient=False):
    return FinalAnswer(answer=answer, cited_cve_ids=list(cves), insufficient_evidence=insufficient)


# ---------------------------------------------------------------- find_ungrounded
def test_grounded_answer_passes():
    assert find_ungrounded(fa("CVE-2021-44228 was added to KEV on 2021-12-10.", ["CVE-2021-44228"]), LOG4SHELL) == []


def test_written_out_dates_are_checked_too():
    # real qwen3:1.7b failure: an invented "April 14, 2023" must not slip past verify
    assert find_ungrounded(fa("CVE-2021-44228 was added on April 14, 2023."), LOG4SHELL) == ["2023-04-14"]
    assert find_ungrounded(fa("CVE-2021-44228 was added on December 10, 2021."), LOG4SHELL) == []


def test_ungrounded_cve_in_text_is_reported():
    assert find_ungrounded(fa("See also CVE-2021-45046."), LOG4SHELL) == ["CVE-2021-45046"]


def test_ungrounded_cve_in_citations_is_reported():
    assert find_ungrounded(fa("Log4Shell is in KEV.", ["CVE-2021-44228", "CVE-2021-4104"]), LOG4SHELL) == ["CVE-2021-4104"]


def test_cve_ids_are_normalised_before_comparing():
    # lower case and an en dash in the answer still match the canonical ID in the evidence
    assert find_ungrounded(fa("cve–2021-44228 is listed.", ["cve-2021-44228"]), LOG4SHELL) == []


def test_not_found_result_grounds_a_negative_answer():
    assert find_ungrounded(fa("CVE-2099-12345 is not in the KEV catalog.", ["CVE-2099-12345"]), FAKE) == []


def test_cve_only_in_question_is_not_grounded():
    q = "When was CVE-2099-12345 added?"
    assert find_ungrounded(fa("CVE-2099-12345 was added on 2023-01-05."), "", q) == ["CVE-2099-12345", "2023-01-05"]


def test_ungrounded_date_is_reported():
    assert find_ungrounded(fa("CVE-2021-44228 was added on 2021-12-11."), LOG4SHELL) == ["2021-12-11"]


def test_due_date_from_evidence_is_grounded():
    due = json.loads(LOG4SHELL)["entry"]["due_date"]
    assert find_ungrounded(fa(f"The due date was {due}."), LOG4SHELL) == []


def test_ungrounded_count_is_reported():
    assert find_ungrounded(fa("Microsoft had 40 entries added in 2024."), MS_2024, "How many Microsoft in 2024?") == ["40"]


def test_grounded_count_passes():
    assert find_ungrounded(fa("Microsoft had 36 entries added in 2024."), MS_2024, "How many Microsoft in 2024?") == []


def test_thousands_separator_is_stripped():
    assert find_ungrounded(fa("The catalog has 1,819 entries."), TOTAL) == []


def test_number_echoed_from_the_question_is_not_a_new_claim():
    # "2024" is in the question; the evidence only has it inside dates
    assert find_ungrounded(fa("In 2024, 36 Microsoft entries were added."), MS_2024,
                           "How many Microsoft entries were added in 2024?") == []


def test_digits_inside_cve_ids_and_dates_are_not_counts():
    # 44228 and 12 must not be checked as standalone numbers
    assert find_ungrounded(fa("CVE-2021-44228 was added on 2021-12-10."), LOG4SHELL) == []


def test_results_are_deduplicated_in_order_of_first_appearance():
    got = find_ungrounded(fa("CVE-2020-0001 then 2020-02-02 then CVE-2020-0001 again, 77 and 77."), LOG4SHELL)
    assert got == ["CVE-2020-0001", "2020-02-02", "77"]


def test_abstention_without_facts_passes():
    assert find_ungrounded(fa("The tools did not return enough to answer.", insufficient=True), "") == []


# ---------------------------------------------------------------- verify_node
def state_with(final: FinalAnswer, evidence: str, attempts: int = 0, question: str = "Q?"):
    return {"messages": [HumanMessage(question)], "final": final.model_dump(),
            "tool_evidence": [{"tool": "t", "args": {}, "tool_call_id": "1", "output": evidence}] if evidence else [],
            "verify_attempts": attempts}


def test_verify_node_grounded_keeps_final():
    update = verify_node(state_with(fa("Added 2021-12-10.", ["CVE-2021-44228"]), LOG4SHELL))
    assert update.get("verify_attempts") == 1
    assert "final" not in update or update["final"] is not None


def test_verify_node_first_failure_sends_specific_feedback():
    update = verify_node(state_with(fa("Added 2021-12-11, see CVE-2021-45046."), LOG4SHELL))
    assert update["verify_attempts"] == 1 and update["final"] is None
    (msg,) = update["messages"]
    assert isinstance(msg, HumanMessage) and msg.name == "verifier"
    # names EVERY ungrounded value and tells the model what to do about it
    assert "2021-12-11" in msg.content and "CVE-2021-45046" in msg.content
    assert "tool" in msg.content.lower()


def test_verify_node_second_failure_abstains():
    update = verify_node(state_with(fa("Added 2021-12-11."), LOG4SHELL, attempts=1))
    assert update["verify_attempts"] == 2
    assert update["final"] == FinalAnswer(answer=ABSTENTION_TEXT, insufficient_evidence=True).model_dump()


def test_verify_uses_only_this_runs_evidence():
    # the conversation mentions 2021-12-10, but this run's tool_evidence is empty
    s = state_with(fa("Added 2021-12-10."), "")
    s["messages"].insert(0, AIMessage("Earlier I said 2021-12-10."))
    assert verify_node(s)["final"] is None


# ---------------------------------------------------------------- end to end in the graph
class Scripted:
    def __init__(self, *msgs):
        self._msgs = iter(msgs)

    def bind_tools(self, tools, **kw):
        return self

    def invoke(self, messages, *a, **kw):
        return next(self._msgs)


def call(name, args, id_):
    return AIMessage("", tool_calls=[{"name": name, "args": args, "id": id_}])


def final_msg(answer, cves=()):
    return AIMessage(json.dumps({"answer": answer, "cited_cve_ids": list(cves), "evidence": [],
                                 "insufficient_evidence": False}))


def test_graph_with_real_verify_corrects_after_feedback():
    model = Scripted(call("get_cve", {"cve_id": "CVE-2021-44228"}, "c1"),
                     final_msg("Added 2021-12-11."),            # wrong date -> feedback
                     final_msg("Added 2021-12-10.", ["CVE-2021-44228"]))
    answer, state = ask(build_graph(model, with_verify=True), "When was Log4Shell added?")
    assert answer.answer == "Added 2021-12-10." and state["verify_attempts"] == 2


def test_graph_with_real_verify_abstains_after_two_failures():
    model = Scripted(final_msg("Added 2021-12-11."), final_msg("Added 2021-12-12."))
    answer, _ = ask(build_graph(model, with_verify=True), "When was Log4Shell added?")
    assert answer.insufficient_evidence is True and answer.answer == ABSTENTION_TEXT
