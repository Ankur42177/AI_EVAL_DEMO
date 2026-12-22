"""Eval tasks harvested from live traffic: the data flywheel.

    bad answer in production -> online eval flags it -> trace_to_task.py writes a task here
    -> the task joins the suite -> the fix is measured -> it never silently comes back

scripts/trace_to_task.py APPENDS entries above the marker line below. Expected values are code
expressions evaluated against the snapshot at import, exactly like evals/tasks.py: nothing is
copied from the model's (possibly wrong) answer. Every generated task starts in the
"capability" suite with a REVIEW note. Read it, fix expected_behavior if needed, and promote it
to "regression" only once it passes reliably.

Run them:  uv run python scripts/run_evals.py --agent graph --suite traces
"""

from __future__ import annotations

from evals.tasks import Task
from kev_analyst.db import connect
from kev_analyst.queries import count_kev, get_cve  # noqa: F401  (used by generated entries)


def _entry(conn, cve_id: str) -> dict:
    e = get_cve(conn, cve_id)
    assert e is not None, f"{cve_id} is no longer in the snapshot: review this trace task"
    return e


def build_trace_tasks(conn) -> list[Task]:
    tasks: list[Task] = []
    # --- trace_to_task.py appends new tasks above this line ---
    return tasks


TRACE_TASKS: list[Task] = build_trace_tasks(connect())
