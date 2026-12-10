"""Agreement and Cohen's kappa, with numbers you can check by hand."""

import pytest

from kev_analyst.calibration import agreement, cohens_kappa, compare


def _labels(pairs):
    """pairs: {(human, judge): count} -> two parallel label lists."""
    h, j = [], []
    for (a, b), n in pairs.items():
        h += [a] * n
        j += [b] * n
    return h, j


def test_worked_example_kappa_is_one_half():
    # 20 transcripts: both PASS 8, human PASS/judge FAIL 2, human FAIL/judge PASS 3, both FAIL 7
    # p_o = 15/20 = 0.75. Human PASS rate 0.50, judge PASS rate 0.55.
    # p_e = 0.50*0.55 + 0.50*0.45 = 0.50. kappa = (0.75 - 0.50) / (1 - 0.50) = 0.50
    h, j = _labels({("PASS", "PASS"): 8, ("PASS", "FAIL"): 2, ("FAIL", "PASS"): 3, ("FAIL", "FAIL"): 7})
    assert agreement(h, j) == pytest.approx(0.75)
    assert cohens_kappa(h, j) == pytest.approx(0.50)


def test_high_agreement_can_still_be_chance_level():
    # Judge always says PASS; 18 of 20 answers really pass. 90% agreement, kappa 0.
    h, j = _labels({("PASS", "PASS"): 18, ("FAIL", "PASS"): 2})
    assert agreement(h, j) == pytest.approx(0.90)
    assert cohens_kappa(h, j) == pytest.approx(0.0)


def test_perfect_and_degenerate_agreement():
    assert cohens_kappa(["PASS", "FAIL"], ["PASS", "FAIL"]) == 1.0
    assert cohens_kappa(["PASS", "PASS"], ["PASS", "PASS"]) == 1.0


def test_mismatched_lengths_and_empty_inputs_raise():
    with pytest.raises(ValueError):
        agreement(["PASS"], [])
    with pytest.raises(ValueError):
        cohens_kappa([], [])


def test_compare_excludes_unknown_and_unmatched_and_lists_disagreements():
    human = {"t01#t0": "PASS", "t02#t0": "FAIL", "t03#t0": "PASS", "t04#t0": "PASS"}
    judge = {"t01#t0": "PASS", "t02#t0": "PASS", "t03#t0": "UNKNOWN"}
    res = compare(human, judge)
    assert res["n"] == 2 and res["excluded_unknown"] == 1 and res["unmatched"] == 1
    assert res["agreement"] == pytest.approx(0.5)
    assert res["disagreements"] == ["t02#t0"]
