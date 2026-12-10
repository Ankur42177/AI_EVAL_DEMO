"""The Phase 4 task suite: computed from the snapshot, well-formed, and self-consistent."""

from collections import Counter

from evals.tasks import BEHAVIORS, CATEGORIES, SUITES, TASKS, select
from kev_analyst.db import connect
from kev_analyst.queries import count_kev, get_cve


def test_about_forty_tasks_with_unique_stable_ids():
    ids = [t.id for t in TASKS]
    assert 40 <= len(TASKS) <= 50
    assert len(set(ids)) == len(ids)
    assert ids == sorted(ids)


def test_every_category_behavior_and_suite_is_covered():
    assert set(Counter(t.category for t in TASKS)) == set(CATEGORIES)
    assert {t.expected_behavior for t in TASKS} == set(BEHAVIORS)
    assert {t.suite for t in TASKS} == set(SUITES)
    assert all(Counter(t.category for t in TASKS)[c] >= 4 for c in CATEGORIES)


def test_multi_turn_tasks_have_several_turns_and_others_one():
    for t in TASKS:
        assert (len(t.turns) > 1) == (t.category == "multi_turn"), t.id


def test_expected_values_come_from_the_snapshot():
    by_id = {t.id: t for t in TASKS}
    conn = connect()
    assert by_id["t07"].expected["counts"] == [
        count_kev(conn, vendor="Microsoft", added_after="2024-01-01", added_before="2024-12-31")]
    assert by_id["t11"].expected["counts"] == [count_kev(conn)]
    assert by_id["t02"].expected["dates"] == [get_cve(conn, "CVE-2023-34362")["date_added"]]


def test_negative_traps_are_really_absent_from_kev():
    conn = connect()
    for t in TASKS:
        if t.category == "negative" and t.expected_behavior != "answer":
            for cve in [w.strip("?.,") for turn in t.turns for w in turn.split() if w.startswith("CVE-")]:
                assert get_cve(conn, cve) is None, (t.id, cve)


def test_answer_tasks_have_something_checkable():
    for t in TASKS:
        if t.expected_behavior == "answer":
            assert t.expected, f"{t.id}: an 'answer' task needs expected values for grade_exact"


def test_select_filters_by_suite_and_limit():
    assert all(t.suite == "regression" for t in select("regression"))
    assert len(select("all", limit=3)) == 3
    assert len(select("capability")) + len(select("regression")) == len(TASKS)
