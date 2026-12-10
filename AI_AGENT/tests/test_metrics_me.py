"""[ME] tests for metrics.pass_at_k and metrics.pass_hat_k. They fail until you implement them.

Run: uv run pytest -m me tests/test_metrics_me.py
(The default `uv run pytest` skips the `me` marker so CI stays green meanwhile.)
"""

from math import comb

import pytest

from kev_analyst.metrics import pass_at_k, pass_hat_k

pytestmark = pytest.mark.me


@pytest.mark.parametrize("n, c, k, expected", [
    (10, 3, 3, 1 - comb(7, 3) / comb(10, 3)),   # 1 - 35/120 = 0.7083...
    (3, 1, 3, 1.0),                             # n - c < k: every draw of 3 includes the pass
    (3, 1, 1, 1 / 3),                           # pass@1 is the plain success rate
    (5, 0, 3, 0.0),                             # never passed: no k helps
    (5, 5, 3, 1.0),                             # always passed
    (20, 10, 2, 1 - comb(10, 2) / comb(20, 2)),  # 1 - 45/190
])
def test_pass_at_k(n, c, k, expected):
    assert pass_at_k(n, c, k) == pytest.approx(expected)


@pytest.mark.parametrize("n, c, k, expected", [
    (10, 3, 3, comb(3, 3) / comb(10, 3)),       # 1/120: three passes out of ten, all three drawn
    (10, 9, 5, comb(9, 5) / comb(10, 5)),       # 126/252 = 0.5
    (3, 2, 1, 2 / 3),                           # pass^1 == pass@1 == c/n
    (5, 0, 2, 0.0),
    (5, 5, 5, 1.0),
    (3, 2, 3, 0.0),                             # c < k: can't draw k passes
])
def test_pass_hat_k(n, c, k, expected):
    assert pass_hat_k(n, c, k) == pytest.approx(expected)


def test_pass_at_k_is_never_below_pass_hat_k():
    for n in range(1, 7):
        for c in range(n + 1):
            for k in range(1, n + 1):
                assert pass_at_k(n, c, k) >= pass_hat_k(n, c, k) - 1e-12


def test_k_equal_one_agrees_for_both():
    assert pass_at_k(8, 6, 1) == pytest.approx(pass_hat_k(8, 6, 1)) == pytest.approx(0.75)


def test_unbiased_estimator_not_plug_in_formula():
    # plug-in 1 - (1 - c/n)**k = 1 - 0.7**3 = 0.657, but the unbiased estimate is 0.708
    assert pass_at_k(10, 3, 3) == pytest.approx(0.7083333, abs=1e-6)


@pytest.mark.parametrize("fn", [pass_at_k, pass_hat_k])
@pytest.mark.parametrize("n, c, k", [(3, 1, 4), (3, 4, 1), (3, -1, 1), (0, 0, 1), (3, 1, 0)])
def test_invalid_arguments_raise_value_error(fn, n, c, k):
    with pytest.raises(ValueError):
        fn(n, c, k)
