"""Phase 2: the same questions, now answered by the create_agent agent WITH tools.

  uv run python scripts/run_phase2.py --dry-run
  uv run python scripts/run_phase2.py --limit 3 --show 3     # print 3 full trajectories
  uv run python scripts/run_phase2.py --bad-tools            # Phase 5 exp. 3 (vague tools)
"""

from __future__ import annotations

import sys
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # make `evals` importable

from langchain_core.messages import AIMessage, messages_to_dict
from langchain_core.utils.function_calling import convert_to_openai_tool
from langgraph.errors import GraphRecursionError

from evals.phase1_questions import QUESTIONS
from kev_analyst import runner
from kev_analyst.agent_v1 import (
    DEFAULT_RECURSION_LIMIT,
    SYSTEM_PROMPT_V1,
    ask,
    build_agent,
    final_answer,
    format_trajectory,
    tool_calls,
)
from kev_analyst.cache import ResponseCache, cache_key
from kev_analyst.config import get_settings, model_kwargs, require_credentials
from kev_analyst.cost import BudgetExceeded, CostTracker, estimate_usd
from kev_analyst.db import connect
from kev_analyst.queries import catalog_meta
from kev_analyst.tools import TOOLS
from kev_analyst.tools_bad import BAD_TOOLS

PHASE = "phase2"


def main() -> int:
    args = runner.parse_args(__doc__.splitlines()[0], add_args=_phase2_args)
    settings = get_settings()
    model_name = args.model or settings.agent_model
    tools = BAD_TOOLS if args.bad_tools else TOOLS
    tool_schemas = [convert_to_openai_tool(t) for t in tools]
    questions = QUESTIONS[: args.limit] if args.limit else QUESTIONS
    variant = "bad_tools" if args.bad_tools else "good_tools"

    if args.dry_run:
        for q in questions:
            print(f"[{q.id}] ({q.category}, expect {q.expected_behavior}) {q.question}")
        # an agent run is ~2-4 model calls, and each call re-sends tools + history
        n_calls = len(questions) * args.trials * 3
        chars = n_calls * (len(SYSTEM_PROMPT_V1) + len(str(tool_schemas)) + 1500)
        est = estimate_usd(model_name, chars, n_calls)
        print(f"\nDRY RUN ({variant}): ~{n_calls} model calls to {model_name}, estimated ~${est:.4f}. "
              "No API calls made.")
        return 0

    runner.require_predictions(PHASE)
    require_credentials(model_name)

    tracker = CostTracker(budget_usd=args.budget or settings.run_budget_usd)
    cache = ResponseCache(enabled=not args.no_cache)
    agent = build_agent(model_name, tools=tools, effort=args.effort, temperature=args.temperature)
    sent = model_kwargs(args.effort, model=model_name, temperature=args.temperature)
    version = catalog_meta(connect())["catalog_version"]
    out_path, summary_path = runner.new_run_paths(PHASE)
    shown = 0

    try:
        for trial in range(args.trials):
            for q in questions:
                key = cache_key(model_name, [{"role": "system", "content": SYSTEM_PROMPT_V1},
                                             {"role": "human", "content": q.question}],
                                tools=tool_schemas, model_kwargs=sent, trial=trial)
                messages = cache.get(key)
                cached = messages is not None
                error = None
                if not cached:
                    try:
                        messages = ask(agent, q.question, recursion_limit=DEFAULT_RECURSION_LIMIT)
                        cache.put(key, messages)
                    except GraphRecursionError as err:  # the step limit hit: record, don't crash
                        messages, error = [], f"recursion_limit: {err}"
                usd = sum(tracker.add_message(model_name, m, cached=cached)
                          for m in messages if isinstance(m, AIMessage))
                runner.append_jsonl(out_path, {
                    "phase": PHASE, "variant": variant, "id": q.id, "trial": trial,
                    "category": q.category, "question": q.question,
                    "expected_behavior": q.expected_behavior, "expected": q.expected,
                    "expected_text": q.expected_text, "answer": final_answer(messages),
                    "tool_calls": tool_calls(messages), "messages": messages_to_dict(messages),
                    "error": error, "usd": usd, "cached": cached, "model": model_name, "model_kwargs": sent,
                    "catalog_version": version, "ts": datetime.now(UTC).isoformat(),
                })
                if shown < args.show:
                    print(f"\n===== {q.id}: {q.question}\n{format_trajectory(messages)}")
                    shown += 1
                else:
                    print(f"[{q.id} t{trial}] {'(cache) ' if cached else ''}{final_answer(messages)[:100]!r}")
    except BudgetExceeded as err:
        print(f"\nSTOPPED: {err}")
        runner.write_summary(summary_path, {**tracker.summary(), "stopped": str(err)})
        return 3

    runner.write_summary(summary_path, {**tracker.summary(), "cache_hits": cache.hits,
                                        "model": model_name, "variant": variant,
                                        "questions": len(questions), "trials": args.trials,
                                        "catalog_version": version})
    print(f"\nSaved {out_path}\nCost: {tracker.summary()}")
    return 0


def _phase2_args(p) -> None:
    p.add_argument("--bad-tools", action="store_true", help="use tools_bad.py (Phase 5 experiment 3)")
    p.add_argument("--show", type=int, default=0, help="print the first N full trajectories")


if __name__ == "__main__":
    raise SystemExit(main())
