"""Judge calibration: does the LLM judge agree with a human (you) on the same transcripts?

Workflow: run evals with the judge on, hand-label ~20 transcripts BLIND (without seeing the
judge's verdict) with scripts/label_for_calibration.py, then compare here. Iterate on the
judge rubric (graders.FAITHFULNESS_PROMPT) until agreement is acceptable. A common bar is
kappa >= 0.6 ("substantial"); below ~0.4, don't put the judge's number in a report.

Why kappa and not just % agreement: if 90% of answers are faithful, a judge that always says
PASS agrees 90% of the time while knowing nothing. Cohen's kappa subtracts the agreement you
would get by chance from each rater's base rates:

    kappa = (p_observed - p_expected) / (1 - p_expected)
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Hashable, Mapping, Sequence


def agreement(a: Sequence[str], b: Sequence[str]) -> float:
    """Fraction of items where the two raters gave the same label."""
    _check(a, b)
    return sum(x == y for x, y in zip(a, b)) / len(a)


def cohens_kappa(a: Sequence[str], b: Sequence[str]) -> float:
    """Cohen's kappa for two raters over the same items (any number of label values).

    Degenerate case: if both raters always use the same single label, chance agreement is 1
    and kappa is undefined; we return 1.0 when they agree perfectly (nothing to correct for).
    """
    _check(a, b)
    n = len(a)
    p_o = agreement(a, b)
    ca, cb = Counter(a), Counter(b)
    p_e = sum((ca[label] / n) * (cb[label] / n) for label in set(ca) | set(cb))
    if p_e == 1.0:
        return 1.0 if p_o == 1.0 else 0.0
    return (p_o - p_e) / (1 - p_e)


def compare(human: Mapping[Hashable, str], judge: Mapping[Hashable, str]) -> dict:
    """Compare human labels and judge verdicts keyed by (task_id, trial).

    UNKNOWN judge verdicts and items only one side labelled are excluded, and counted, so a
    judge cannot raise its agreement by refusing to decide.
    """
    keys = [k for k in human if k in judge]
    unknown = [k for k in keys if judge[k] == "UNKNOWN"]
    keys = [k for k in keys if judge[k] != "UNKNOWN"]
    h = [human[k] for k in keys]
    j = [judge[k] for k in keys]
    confusion = Counter(zip(h, j))
    return {
        "n": len(keys),
        "excluded_unknown": len(unknown),
        "unmatched": len([k for k in human if k not in judge]),
        "agreement": agreement(h, j) if keys else None,
        "kappa": cohens_kappa(h, j) if keys else None,
        "confusion": {f"human={a} judge={b}": n for (a, b), n in sorted(confusion.items())},
        "disagreements": [k for k in keys if human[k] != judge[k]],
    }


def _check(a: Sequence, b: Sequence) -> None:
    if len(a) != len(b):
        raise ValueError(f"raters labelled different numbers of items: {len(a)} vs {len(b)}")
    if not a:
        raise ValueError("no items to compare")
