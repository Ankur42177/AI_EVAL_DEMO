"""Phase 1 question set and run plumbing (offline)."""

import pytest

from evals.phase1_questions import QUESTIONS
from kev_analyst import runner


def test_fifteen_unique_questions_with_valid_behaviours():
    assert len(QUESTIONS) == 15
    assert len({q.id for q in QUESTIONS}) == 15
    assert {q.expected_behavior for q in QUESTIONS} == {"answer", "abstain", "correct_premise"}


def test_expected_answers_come_from_the_snapshot():
    by_id = {q.id: q for q in QUESTIONS}
    assert by_id["q08"].expected == {"count": 36}           # Microsoft added in 2024
    assert by_id["q09"].expected == {"count": 363}          # known ransomware
    assert by_id["q15"].expected == {"count": 1819}
    assert by_id["q12"].expected == {"known_ransomware": "Known"}  # false premise "No"
    assert by_id["q07"].expected["in_kev"] is False         # xz backdoor not in KEV


def test_every_trap_category_is_present():
    cats = {q.category for q in QUESTIONS}
    assert {"negative_fake", "negative_not_in_kev", "false_premise", "out_of_scope", "count"} <= cats


def test_predictions_gate(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "RUNS_DIR", tmp_path)
    tpl = tmp_path / "templates"
    tpl.mkdir()
    (tpl / "PREDICTIONS_phase1.md").write_text("template")
    monkeypatch.setattr(runner, "TEMPLATES_DIR", tpl)
    monkeypatch.setattr(runner, "PROJECT_ROOT", tmp_path)

    with pytest.raises(SystemExit, match="No predictions"):
        runner.require_predictions("phase1")
    (tmp_path / "phase1").mkdir()
    (tmp_path / "phase1" / "PREDICTIONS.md").write_text("template")
    with pytest.raises(SystemExit, match="unfilled template"):
        runner.require_predictions("phase1")
    (tmp_path / "phase1" / "PREDICTIONS.md").write_text("I predict 9 hallucinations.")
    assert runner.require_predictions("phase1").exists()
