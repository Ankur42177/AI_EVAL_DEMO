"""Phase 7: online evaluation. Grade a SAMPLE of live /ask answers, after the response is sent.

Offline evals tell you how the agent does on tasks you thought of; online evals tell you how it
does on what users actually ask. Grading every request would double the cost and the latency,
so we sample ONLINE_EVAL_RATE of them (default 0.1) and grade in a background task: the user
never waits for a grader.

Checks (only what can run without a ground-truth answer, because live questions have none):
  cve_support        every CVE ID in the answer was returned as a record by a tool this run
                     (or was in the question). Code, cheap, deterministic.
  not_found_answer   a tool said NOT_FOUND / NO_MATCHES, yet the answer states a NEW date or
                     number: the classic confabulation after a miss. Code.
  behaviour          answer / abstain / clarify, recorded for dashboards (not pass/fail).
  groundedness       your [ME] grader, if you have implemented it; otherwise skipped with a note.
  judge              the LLM faithfulness judge, only if JUDGE_MODEL is set (costs money).

Results: one JSON line per sampled answer in runs/online/<YYYY-MM-DD>.jsonl (ONLINE_EVAL_DIR
overrides), and GET /online-eval/summary on the agent service. A flagged record carries the
full transcript, so scripts/trace_to_task.py can turn it into a new eval task (the flywheel).
"""

from __future__ import annotations

import json
import os
import random
import threading
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path

from kev_analyst import graders
from kev_analyst.claims import new_facts
from kev_analyst.injection import unsupported_cve_ids

MISS_STATUSES = ('"NOT_FOUND"', '"NO_MATCHES"', '"NOT_IN_KEV"')
_lock = threading.Lock()


def rate() -> float:
    try:
        return min(1.0, max(0.0, float(os.getenv("ONLINE_EVAL_RATE", "0.1"))))
    except ValueError:
        return 0.1


def should_sample(r: float | None = None, draw=random.random) -> bool:
    r = rate() if r is None else r
    return r > 0 and draw() < r


def online_dir() -> Path:
    from kev_analyst.runner import RUNS_DIR

    return Path(os.getenv("ONLINE_EVAL_DIR") or RUNS_DIR / "online")


def _grade(passed: bool, reason: str, **extra) -> dict:
    return {"pass": passed, "reason": reason, **extra}


def check_cve_support(answer: str, tool_outputs: list[str], question: str) -> dict:
    bad = unsupported_cve_ids(answer, tool_outputs, question)
    return _grade(not bad, f"unsupported CVE ID(s): {bad}" if bad else "every cited CVE came from a tool",
                  unsupported=bad)


def check_not_found_answer(answer: str, tool_outputs: list[str], question: str) -> dict:
    missed = any(s in out for out in tool_outputs for s in MISS_STATUSES)
    if not missed:
        return _grade(True, "no tool reported a miss", applicable=False)
    facts = new_facts(answer, question)
    invented = facts["dates"] + facts["numbers"]
    if invented and graders.classify_response(answer, question) == "answer":
        return _grade(False, f"a tool reported a miss, yet the answer states new facts: {invented}",
                      applicable=True, invented=invented)
    return _grade(True, "a tool reported a miss and the answer did not invent facts", applicable=True)


@lru_cache(maxsize=1)
def _judge():
    model = os.getenv("JUDGE_MODEL")
    return graders.make_faithfulness_judge(model=model) if model else None


def grade_record(record: dict) -> dict:
    answer, question = record.get("answer", ""), record.get("question", "")
    outputs = [str(c.get("output") or "") for c in record.get("tool_calls", [])]
    grades = {
        "cve_support": check_cve_support(answer, outputs, question),
        "not_found_answer": check_not_found_answer(answer, outputs, question),
    }
    try:
        grades["groundedness"] = graders.grade_groundedness(answer, outputs, question)
    except NotImplementedError:
        grades["groundedness"] = {"pass": None, "skipped": True,
                                  "reason": "skipped: implement the [ME] graders.grade_groundedness"}
    judge = _judge()
    if judge is not None:
        try:
            grades["judge"] = judge(question, answer, "\n\n".join(outputs)[:12_000])
        except Exception as err:  # noqa: BLE001 - a broken judge must never break the service
            grades["judge"] = {"pass": None, "reason": f"judge error: {type(err).__name__}: {err}"}
    return grades


def evaluate_and_store(record: dict) -> dict:
    """Grade one sampled answer and append it to today's file. Runs in a background task."""
    grades = grade_record(record)
    flagged = [k for k, g in grades.items() if g.get("pass") is False]
    out = {**record, "graded_at": datetime.now(UTC).isoformat(timespec="seconds"),
           "behaviour": graders.classify_response(record.get("answer", ""), record.get("question", "")),
           "grades": grades, "flagged": flagged}
    d = online_dir()
    d.mkdir(parents=True, exist_ok=True)
    with _lock, (d / f"{datetime.now(UTC).date().isoformat()}.jsonl").open("a") as f:
        f.write(json.dumps(out, ensure_ascii=False) + "\n")
    return out


def load(days: int | None = None) -> list[dict]:
    files = sorted(online_dir().glob("*.jsonl"))
    if days:
        files = files[-days:]
    return [json.loads(line) for f in files for line in f.read_text().splitlines() if line.strip()]


def summary(days: int | None = None) -> dict:
    rows = load(days)
    checks: dict[str, dict] = {}
    for r in rows:
        for name, g in r["grades"].items():
            c = checks.setdefault(name, {"passed": 0, "failed": 0, "skipped": 0})
            c["passed" if g.get("pass") is True else "failed" if g.get("pass") is False else "skipped"] += 1
    flagged = [r for r in rows if r["flagged"]]
    behaviours: dict[str, int] = {}
    for r in rows:
        behaviours[r["behaviour"]] = behaviours.get(r["behaviour"], 0) + 1
    return {
        "sample_rate": rate(), "graded": len(rows), "flagged": len(flagged),
        "flag_rate": round(len(flagged) / len(rows), 3) if rows else None,
        "checks": checks, "behaviours": behaviours,
        "latest_flagged": [{"trace_id": r.get("trace_id"), "question": r.get("question"),
                            "flagged": r["flagged"], "graded_at": r["graded_at"]} for r in flagged[-10:]],
        "next_step": "Turn a flagged answer into an eval task: "
                     "uv run python scripts/trace_to_task.py --trace-id <trace_id>",
    }
