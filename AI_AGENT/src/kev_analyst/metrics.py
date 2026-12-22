"""pass@k and pass^k: the two ways to summarise k trials of the same task.

Implemented (was a [ME] exercise; tests: tests/test_metrics_me.py). What it taught: the same
n trials answer two different questions, "can it ever do this?" (pass@k) and "can I rely on
it every time?" (pass^k), and both need the unbiased estimator, not the plug-in formula.
"""

from __future__ import annotations

from math import comb


def _check(n: int, c: int, k: int) -> None:
    if n < 1:
        raise ValueError(f"n must be >= 1, got {n}")
    if not 0 <= c <= n:
        raise ValueError(f"c must be in [0, n={n}], got {c}")
    if not 1 <= k <= n:
        raise ValueError(f"k must be in [1, n={n}], got {k}")


def pass_at_k(n: int, c: int, k: int) -> float:
    """Probability that AT LEAST ONE of k trials passes ("can it ever do this?").

    You ran a task n times and c runs passed. The unbiased estimator (Chen et al., 2021,
    the Codex/HumanEval paper) draws k of the n runs without replacement:

        pass@k = 1 - C(n - c, k) / C(n, k)

    i.e. 1 minus the probability that all k drawn runs are failures.
    Do not use 1 - (1 - c/n)**k: plugging the sample rate into the formula is biased.

    Args:
        n: number of trials run (n >= 1).
        c: number of passing trials (0 <= c <= n).
        k: how many attempts the user gets (1 <= k <= n).

    Returns:
        A float in [0, 1]. pass@1 == c / n.

    Raises:
        ValueError: if n < 1, c is outside [0, n], or k is outside [1, n].

    When n - c < k every draw must contain a pass, so the answer is 1.0
    (math.comb(n - c, k) is already 0 then, so no special case is needed).
    """
    _check(n, c, k)
    return 1 - comb(n - c, k) / comb(n, k)


def pass_hat_k(n: int, c: int, k: int) -> float:
    """Probability that ALL k trials pass ("can I rely on it every time?").

    The unbiased estimator (as used by tau-bench) draws k of the n runs without replacement:

        pass^k = C(c, k) / C(n, k)

    It estimates p**k, where p is the per-trial success rate. It falls fast: a task that
    passes 90% of the time has pass^5 ~ 0.59. Reliability-critical products (a security
    analyst trusting the answer) care about pass^k; exploration tools (generate 5 options,
    a human picks one) care about pass@k.

    Args / Raises: same as pass_at_k.

    Returns:
        A float in [0, 1]. pass^1 == c / n. When c < k, math.comb(c, k) is 0, so it is 0.0.
    """
    _check(n, c, k)
    return comb(c, k) / comb(n, k)
