"""Phase 4: run the task suite against an agent, grade every trial, write a report.

  uv run python scripts/run_evals.py --agent fake                     # offline demo: free, ~1 s
  uv run python scripts/run_evals.py --agent fake --suite regression --k 5
  uv run python scripts/run_evals.py --agent v1 --dry-run             # plan + cost estimate, no calls
  uv run python scripts/run_evals.py --agent graph --suite regression --limit 10
  uv run python scripts/run_evals.py --agent v1 --judge llm           # add the LLM faithfulness judge

Writes runs/evals/<run_id>/: results.jsonl (one row per task x trial, with every grade),
report.md (per-category and per-suite tables), summary.json (tokens, dollars, cache hits) and
failures/<task>_t<trial>.md (one transcript per failing trial, with a triage checklist).
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # make `evals` importable

from langchain_core.callbacks import get_usage_metadata_callback
from langchain_core.messages import AIMessage, messages_to_dict
from langgraph.errors import GraphRecursionError

from evals.tasks import CATEGORIES, SUITES, select
from kev_analyst import eval_harness as h
from kev_analyst import runner
from kev_analyst.agent_v1 import format_trajectory, tool_calls
from kev_analyst.cache import ResponseCache, cache_key
from kev_analyst.config import get_settings, model_kwargs
from kev_analyst.cost import BudgetExceeded, CostTracker, estimate_usd
from kev_analyst.db import connect
from kev_analyst.queries import catalog_meta

PHASE = "evals"


def parse_args(argv=None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--agent", choices=("fake", "v1", "graph"), default="fake")
    p.add_argument("--suite", choices=("capability", "regression", "all"), default="all")
    p.add_argument("--k", type=int, default=3, help="trials per task (default 3)")
    p.add_argument("--limit", type=int, default=None, help="only the first N tasks of the suite")
    p.add_argument("--model", default=None, help="override AGENT_MODEL")
    p.add_argument("--judge", choices=("none", "fake", "llm"), default=None,
                   help="faithfulness judge (default: fake for --agent fake, none otherwise)")
    p.add_argument("--with-verify", action="store_true", help="graph agent only: add the verify node")
    p.add_argument("--effort", default=None, choices=("low", "medium", "high", "xhigh", "max"))
    p.add_argument("--dry-run", action="store_true", help="print the plan + cost estimate; no calls")
    p.add_argument("--no-cache", action="store_true")
    p.add_argument("--budget", type=float, default=None, help="override RUN_BUDGET_USD")
    args = p.parse_args(argv)
    if args.judge is None:
        args.judge = "fake" if args.agent == "fake" else "none"
    if args.k < 1:
        p.error("--k must be >= 1")
    return args


def main(argv=None) -> int:
    args = parse_args(argv)
    settings = get_settings()
    model_name = "fake:scripted" if args.agent == "fake" else (args.model or settings.agent_model)
    tasks = select(args.suite, args.limit)
    real = args.agent != "fake"

    if args.dry_run:
        return _dry_run(args, tasks, model_name)
    if real:
        runner.require_predictions(PHASE)
        if model_name.startswith("anthropic"):
            from kev_analyst.config import require_credentials

            require_credentials()

    tracker = CostTracker(budget_usd=args.budget or settings.run_budget_usd)
    cache = ResponseCache(enabled=real and not args.no_cache)
    judge = {"none": None, "fake": h.make_fake_judge, "llm": h.graders.make_faithfulness_judge}[args.judge]
    judge = judge() if judge else None
    version = catalog_meta(connect())["catalog_version"]
    run_id = datetime.now(UTC).strftime("%Y%m%dT%H%M%S_%fZ")
    out_dir = runner.RUNS_DIR / PHASE / run_id
    (out_dir / "failures").mkdir(parents=True)
    sent = model_kwargs(args.effort) if real else {}
    meta = {"run_id": run_id, "agent": args.agent, "model": model_name, "suite": args.suite,
            "k": args.k, "judge": args.judge, "catalog_version": version,
            "with_verify": args.with_verify, "effort": args.effort}
    rows: list[dict] = []
    warned: set[str] = set()
    stopped = None

    try:
        for trial in range(args.k):
            agent = _make_agent(args, model_name, trial)
            for task in tasks:
                key = cache_key(model_name, [{"agent": args.agent, "with_verify": args.with_verify,
                                              "turns": list(task.turns)}],
                                model_kwargs=sent, trial=trial)
                run, cached, error = _cached_run(cache, key), False, None
                if run is not None:
                    cached = True
                else:
                    try:
                        run = h.run_task(agent, task, trial)
                        cache.put(key, _with_structured(run))
                    except GraphRecursionError as err:  # the step limit: a failed trial, not a crash
                        run, error = {"final_text": "", "structured": None, "messages": [],
                                      "turn_answers": []}, f"recursion_limit: {err}"
                usd = 0.0
                if real:
                    for m in run["messages"]:
                        if isinstance(m, AIMessage):
                            usd += _charge(tracker, model_name, m, cached, warned)
                with get_usage_metadata_callback() as cb:  # judge tokens (openevals returns none)
                    grades = h.grade_run(task, run, judge)
                for judge_model, usage in cb.usage_metadata.items():
                    usd += _charge_tokens(tracker, judge_model, usage, warned)
                passed = h.overall_pass(grades) and error is None
                row = {
                    "run_id": run_id, "task_id": task.id, "category": task.category, "suite": task.suite,
                    "trial": trial, "turns": list(task.turns), "expected_behavior": task.expected_behavior,
                    "expected": task.expected, "final_text": run["final_text"],
                    "turn_answers": run.get("turn_answers", []), "structured": run.get("structured"),
                    "tool_calls": tool_calls(run["messages"]), "messages": messages_to_dict(run["messages"]),
                    "grades": grades, "passed": passed, "error": error, "cached": cached, "usd": usd,
                    "agent": args.agent, "model": model_name, "catalog_version": version,
                    "ts": datetime.now(UTC).isoformat(),
                }
                rows.append(row)
                runner.append_jsonl(out_dir / "results.jsonl", row)
                if not passed:
                    (out_dir / "failures" / f"{task.id}_t{trial}.md").write_text(
                        h.failure_markdown(task, row, format_trajectory(run["messages"])))
                print(f"[{task.id} t{trial}] {'PASS' if passed else 'FAIL'} "
                      f"{'(cache) ' if cached else ''}{run['final_text'][:80]!r}")
    except BudgetExceeded as err:
        stopped = str(err)
        print(f"\nSTOPPED: {err}")

    report = h.build_report(rows, meta, CATEGORIES, SUITES) if rows else "# Eval report\n\nNo trials ran.\n"
    (out_dir / "report.md").write_text(report)
    summary = {**meta, **tracker.summary(), "cache_hits": cache.hits, "tasks": len(tasks),
               "trials": len(rows), "passed": sum(r["passed"] for r in rows), "stopped": stopped}
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=2))
    print("\n" + report)
    print(f"Saved {out_dir.relative_to(runner.RUNS_DIR.parent)}/ (results.jsonl, report.md, failures/)")
    print(f"Cost: ${tracker.usd:.4f} over {tracker.calls} model call(s), {cache.hits} cache hit(s)")
    return 3 if stopped else 0


# --------------------------------------------------------------------------- helpers
def _make_agent(args, model_name: str, trial: int):
    if args.agent == "fake":
        return h.FakeAgent(seed=trial)
    if args.agent == "v1":
        from kev_analyst.agent_v1 import build_agent

        return h.V1Adapter(build_agent(model_name, effort=args.effort))
    from kev_analyst.config import make_model

    return h.GraphAdapter(model=make_model(model_name, effort=args.effort), with_verify=args.with_verify)


def _with_structured(run: dict) -> list:
    """Cache the thread; stash the structured answer on the last AIMessage so a cache hit
    grades exactly like the live run did."""
    messages = list(run["messages"])
    if run.get("structured") is not None and messages and isinstance(messages[-1], AIMessage):
        last = messages[-1].model_copy(deep=True)
        last.additional_kwargs["kev_structured"] = run["structured"]
        messages[-1] = last
    return messages


def _cached_run(cache: ResponseCache, key: str) -> dict | None:
    messages = cache.get(key)
    if messages is None:
        return None
    structured = None
    if messages and isinstance(messages[-1], AIMessage):
        structured = messages[-1].additional_kwargs.get("kev_structured")
    final = structured.get("answer", "") if structured else h.final_text_of(messages)
    return {"final_text": final, "structured": structured, "messages": messages, "turn_answers": []}


def _charge(tracker: CostTracker, model: str, message, cached: bool, warned: set) -> float:
    try:
        return tracker.add_message(model, message, cached=cached)
    except KeyError as err:  # e.g. a local model with no price: count it as $0, but say so once
        if model not in warned:
            print(f"(cost) {err}; counting {model} as $0")
            warned.add(model)
        return 0.0


def _charge_tokens(tracker: CostTracker, model: str, usage: dict, warned: set) -> float:
    return _charge(tracker, model, AIMessage("", usage_metadata={
        "input_tokens": usage.get("input_tokens", 0), "output_tokens": usage.get("output_tokens", 0),
        "total_tokens": usage.get("total_tokens", 0)}), False, warned)


def _dry_run(args, tasks, model_name: str) -> int:
    by_cat: dict[str, int] = {}
    for t in tasks:
        by_cat[t.category] = by_cat.get(t.category, 0) + 1
        print(f"[{t.id}] ({t.category}, {t.suite}, expect {t.expected_behavior}) {' / '.join(t.turns)}")
    print(f"\n{len(tasks)} tasks x k={args.k}: " + ", ".join(f"{c}={n}" for c, n in sorted(by_cat.items())))
    if args.agent == "fake":
        print("DRY RUN: --agent fake makes no model calls and costs $0.")
        return 0
    turns = sum(len(t.turns) for t in tasks)
    n_calls = turns * args.k * 3  # ~3 model calls per turn: decide, (tool), answer
    try:
        est = estimate_usd(model_name, n_calls * 3000, n_calls)  # tools + history ~3K chars per call
        print(f"DRY RUN: ~{n_calls} model calls to {model_name}, estimated ~${est:.4f} "
              f"(+ judge calls if --judge llm). No API calls made.")
    except KeyError:
        print(f"DRY RUN: ~{n_calls} model calls to {model_name} (no price on file: local/free model?).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
