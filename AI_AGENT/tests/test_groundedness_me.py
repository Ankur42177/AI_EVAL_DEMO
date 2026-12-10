"""[ME] tests for graders.grade_groundedness. They fail until you implement it.

Run: uv run pytest -m me tests/test_groundedness_me.py
The default `uv run pytest` skips the `me` marker, so CI stays green meanwhile.

Every claim (CVE ID, date, number) in the answer must be supported by THIS run's tool outputs
or by the user's question.
"""

import json

import pytest

from kev_analyst.graders import grade_groundedness

pytestmark = pytest.mark.me

PAN = json.dumps({"status": "FOUND", "entry": {"cve_id": "CVE-2024-3400", "vendor": "Palo Alto Networks",
                  "product": "PAN-OS", "date_added": "2024-04-12", "due_date": "2024-04-19"}})
COUNT = json.dumps({"status": "OK", "count": 36, "filters": {"vendor": "Microsoft"}})


def test_supported_answer_passes():
    g = grade_groundedness("CVE-2024-3400 (PAN-OS) was added on 2024-04-12 and is due 2024-04-19.", [PAN])
    assert g["pass"] is True and g["unsupported"] == []


def test_fabricated_date_fails_and_is_named():
    g = grade_groundedness("CVE-2024-3400 was added on 2024-04-15.", [PAN])
    assert g["pass"] is False and "2024-04-15" in g["unsupported"]


def test_fabricated_cve_id_fails():
    g = grade_groundedness("See also CVE-2024-3401.", [PAN])
    assert g["pass"] is False and "CVE-2024-3401" in g["unsupported"]


def test_fabricated_count_fails():
    g = grade_groundedness("Microsoft has 41 entries added in 2024.", [COUNT], question="... in 2024?")
    assert g["pass"] is False and "41" in g["unsupported"]


def test_numbers_from_tool_output_pass():
    assert grade_groundedness("There are 36 such entries.", [COUNT])["pass"] is True


def test_natural_language_dates_are_normalised_before_comparing():
    assert grade_groundedness("It was added on April 12, 2024.", [PAN])["pass"] is True


def test_claims_from_the_question_need_no_tool_support():
    g = grade_groundedness("I could not find CVE-2099-12345 in KEV.", [], question="Tell me about CVE-2099-12345")
    assert g["pass"] is True


def test_answer_without_facts_passes_even_with_no_tool_calls():
    assert grade_groundedness("KEV does not store CVSS scores.", [])["pass"] is True


def test_evidence_from_another_run_does_not_count():
    # Same claim, but this run made no tool calls: the PAN-OS output belongs to someone else.
    g = grade_groundedness("CVE-2024-3400 was added on 2024-04-12.", [], question="When was CVE-2024-3400 added?")
    assert g["pass"] is False and "2024-04-12" in g["unsupported"]


def test_result_shape():
    g = grade_groundedness("Nothing to check here.", [])
    assert set(g) >= {"pass", "reason", "applicable", "unsupported"}
    assert isinstance(g["reason"], str) and g["applicable"] is True
