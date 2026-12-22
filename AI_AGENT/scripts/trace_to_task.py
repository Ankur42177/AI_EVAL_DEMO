"""The data flywheel: turn one saved /ask transcript into a new eval task stub.

  uv run python scripts/trace_to_task.py --latest-flagged          # newest flagged online-eval answer
  uv run python scripts/trace_to_task.py --trace-id 1600c42c-...   # a specific trace from runs/online/
  uv run python scripts/trace_to_task.py --file saved_response.json   # a saved /ask JSON (curl ... > file)
  uv run python scripts/trace_to_task.py --latest-flagged --dry-run   # print the stub, write nothing

It appends a Task to evals/tasks_from_traces.py. The expected value is a CODE EXPRESSION over
the snapshot (a get_cve field, or count_kev with the filters the agent used), never the
model's answer, which may be the very thing that was wrong. What it cannot compute it leaves
as an explicit REVIEW note.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from kev_analyst import online_eval
from kev_analyst.claims import extract_cve_ids
from kev_analyst.db import connect
from kev_analyst.queries import get_cve

TASKS_FILE = ROOT / "evals" / "tasks_from_traces.py"
MARKER = "    # --- trace_to_task.py appends new tasks above this line ---"
COUNT_FILTERS = ("vendor", "product", "keyword", "added_after", "added_before", "ransomware")
OUT_OF_SCOPE_RE = re.compile(r"\b(cvss|epss|threat actor|patch version|who discovered)\b", re.IGNORECASE)


def find_record(args) -> dict:
    if args.file:
        return json.loads(Path(args.file).read_text())
    rows = online_eval.load()
    if args.trace_id:
        hits = [r for r in rows if str(r.get("trace_id", "")).startswith(args.trace_id)]
        if not hits:
            raise SystemExit(f"No online-eval record with trace id {args.trace_id!r} in {online_eval.online_dir()}.")
        return hits[-1]
    flagged = [r for r in rows if r.get("flagged")]
    if not flagged:
        raise SystemExit(f"No flagged online-eval records in {online_eval.online_dir()} yet.")
    return flagged[-1]


def plan_task(record: dict, conn) -> dict:
    """Decide category, expected_behavior and the expected-value EXPRESSIONS for one transcript."""
    question = record.get("question") or ""
    calls = record.get("tool_calls") or []
    ids = extract_cve_ids(question)
    plan = {"category": "from_trace", "behavior": "answer", "expected": {}, "tools": [], "review": []}

    if OUT_OF_SCOPE_RE.search(question):
        plan.update(category="out_of_scope", behavior="abstain")
        plan["review"].append("KEV does not store this field: an abstention is expected.")
    elif ids:
        cve = ids[0]
        plan["tools"] = ["get_cve"]
        e = get_cve(conn, cve)
        if e is None:
            plan.update(category="negative", behavior="abstain")
            plan["expected_check"] = f"assert get_cve(conn, {cve!r}) is None, 'now in KEV: review'"
        else:
            plan["category"] = "lookup"
            q = question.lower()
            field = ("due_date" if "due" in q else "date_added" if re.search(r"\bwhen\b|added|date", q) else None)
            if field:
                plan["expected"]["dates"] = f"[_entry(conn, {cve!r})[{field!r}]]"
            if "ransomware" in q:
                plan["expected"]["strings"] = f"[_entry(conn, {cve!r})['known_ransomware']]"
            if re.search(r"vendor|product|affect", q):
                plan["expected"]["strings"] = f"[_entry(conn, {cve!r})['vendor'], _entry(conn, {cve!r})['product']]"
            if not plan["expected"]:
                plan["review"].append("Pick the field this question is about and add it to expected.")
    elif counts := [c for c in calls if c.get("name") == "count_kev"]:
        args = {k: v for k, v in (counts[-1].get("args") or {}).items() if k in COUNT_FILTERS and v is not None}
        plan.update(category="filter_aggregate", tools=["count_kev"])
        plan["expected"]["counts"] = f"[count_kev(conn, **{args!r})]"
        plan["review"].append(f"Expected count uses the filters the agent chose {args}: check they match the question.")
    else:
        plan["review"].append("No CVE ID or count in this question: write the expected values by hand.")
    return plan


def render(record: dict, plan: dict, task_id: str) -> str:
    q = record.get("question") or ""
    exp = "{" + ", ".join(f"{k!r}: {v}" for k, v in plan["expected"].items()) + "}"
    flagged = ", ".join(record.get("flagged") or []) or "not flagged"
    answer = (record.get("answer") or "").replace("\n", " ")[:160]
    note = " ".join([f"REVIEW (from trace {record.get('trace_id', '?')}; {flagged}).", *plan["review"]])
    lines = [f"    # {task_id}: harvested {datetime.now(UTC).date().isoformat()} from trace {record.get('trace_id', '?')}",
             f"    # original answer: {answer!r}"]
    if "expected_check" in plan:
        lines.append(f"    {plan['expected_check']}")
    lines.append(f"    tasks.append(Task({task_id!r}, {plan['category']!r}, ({q!r},), {plan['behavior']!r}, "
                 f"'capability', {exp}, {tuple(plan['tools'])!r},\n                      note={note!r}))")
    return "\n".join(lines) + "\n"


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    src = p.add_mutually_exclusive_group(required=True)
    src.add_argument("--trace-id")
    src.add_argument("--latest-flagged", action="store_true")
    src.add_argument("--file")
    p.add_argument("--out", default=str(TASKS_FILE), help=argparse.SUPPRESS)
    p.add_argument("--dry-run", action="store_true")
    args = p.parse_args(argv)

    record = find_record(args)
    out = Path(args.out)
    text = out.read_text()
    if MARKER not in text:
        raise SystemExit(f"{out} has no marker line; restore it before appending tasks.")
    trace = str(record.get("trace_id") or "")
    if trace and trace in text:
        print(f"Trace {trace} is already a task in {out.name}; nothing to do.")
        return 0
    n = len(re.findall(r"tasks\.append\(Task\('tr\d+'", text)) + 1
    stub = render(record, plan_task(record, connect()), f"tr{n:02d}")
    print(stub)
    if args.dry_run:
        print("(dry run: nothing written)")
        return 0
    out.write_text(text.replace(MARKER, stub + MARKER))
    print(f"Appended tr{n:02d} to {out}. Review its note, then run: "
          "uv run python scripts/run_evals.py --agent graph --suite traces")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
