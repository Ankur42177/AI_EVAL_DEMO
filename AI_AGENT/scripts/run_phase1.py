"""Phase 1 baseline: ask the ~15 questions straight to the model, with NO tools.

This is the control group. Every later improvement is measured against it.

  uv run python scripts/run_phase1.py --dry-run            # free: prompts + cost estimate
  uv run python scripts/run_phase1.py --limit 3            # real calls (needs a key + predictions)
  uv run python scripts/run_phase1.py                      # all questions; cached re-runs cost $0
"""

from __future__ import annotations

import sys
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # make `evals` importable

from langchain_core.messages import HumanMessage, SystemMessage

from evals.phase1_questions import QUESTIONS
from kev_analyst import runner
from kev_analyst.cache import ResponseCache, cache_key
from kev_analyst.config import get_settings, make_model, model_kwargs, require_credentials
from kev_analyst.cost import BudgetExceeded, CostTracker, estimate_usd
from kev_analyst.db import connect
from kev_analyst.queries import catalog_meta

PHASE = "phase1"
# Neutral on purpose: no "say I don't know", no "cite sources". Those are Phase 5 changes.
BASELINE_SYSTEM = (
    "You are a security analyst assistant. Answer questions about the CISA Known Exploited "
    "Vulnerabilities (KEV) catalog."
)


def main() -> int:
    args = runner.parse_args(__doc__.splitlines()[0])
    settings = get_settings()
    model_name = args.model or settings.agent_model
    questions = QUESTIONS[: args.limit] if args.limit else QUESTIONS
    n_calls = len(questions) * args.trials

    if args.dry_run:
        chars = 0
        for q in questions:
            chars += len(BASELINE_SYSTEM) + len(q.question)
            print(f"[{q.id}] ({q.category}, expect {q.expected_behavior}) {q.question}")
            print(f"       expected: {q.expected_text}")
        est = estimate_usd(model_name, chars * args.trials, n_calls)
        print(f"\nDRY RUN: {n_calls} call(s) to {model_name}, estimated cost ~${est:.4f} "
              f"(budget ${args.budget or settings.run_budget_usd:.2f}). No API calls made.")
        return 0

    runner.require_predictions(PHASE)
    require_credentials(model_name)

    tracker = CostTracker(budget_usd=args.budget or settings.run_budget_usd)
    cache = ResponseCache(enabled=not args.no_cache)
    model = make_model(model_name, effort=args.effort, temperature=args.temperature)
    sent = model_kwargs(args.effort, model=model_name, temperature=args.temperature)
    version = catalog_meta(connect())["catalog_version"]
    out_path, summary_path = runner.new_run_paths(PHASE)

    try:
        for trial in range(args.trials):
            for q in questions:
                msgs = [SystemMessage(BASELINE_SYSTEM), HumanMessage(q.question)]
                key = cache_key(model_name, [{"role": m.type, "content": m.content} for m in msgs],
                                tools=None, model_kwargs=sent, trial=trial)
                cached = cache.get(key)
                ai = cached[0] if cached else model.invoke(msgs)
                if not cached:
                    cache.put(key, [ai])
                usd = tracker.add_message(model_name, ai, cached=bool(cached))
                runner.append_jsonl(out_path, {
                    "phase": PHASE, "id": q.id, "trial": trial, "category": q.category,
                    "question": q.question, "expected_behavior": q.expected_behavior,
                    "expected": q.expected, "expected_text": q.expected_text,
                    "answer": ai.text, "usage": ai.usage_metadata, "usd": usd, "cached": bool(cached),
                    "model": model_name, "model_kwargs": sent, "catalog_version": version,
                    "ts": datetime.now(UTC).isoformat(),
                })
                print(f"[{q.id} t{trial}] {'(cache) ' if cached else ''}{ai.text[:100]!r}")
    except BudgetExceeded as err:
        print(f"\nSTOPPED: {err}")
        runner.write_summary(summary_path, {**tracker.summary(), "stopped": str(err)})
        return 3

    runner.write_summary(summary_path, {**tracker.summary(), "cache_hits": cache.hits,
                                        "model": model_name, "questions": len(questions),
                                        "trials": args.trials, "catalog_version": version})
    print(f"\nSaved {out_path}")
    print(f"Cost: {tracker.summary()}")
    print("Next: uv run python scripts/label_phase1.py   (label every answer yourself)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
