"""Phase 5: run ONE experiment = the same suite once per variant, one variable changed.

  uv run python scripts/run_experiment.py --list
  uv run python scripts/run_experiment.py exp3-docstrings --dry-run          # plan, no calls
  uv run python scripts/run_experiment.py exp3-docstrings --limit 10 --k 3   # real run
  uv run python scripts/run_experiment.py exp7-injection --agent fake        # offline smoke test
  uv run python scripts/summarize_experiment.py exp3-docstrings              # the table + plot

Each variant writes runs/experiments/<exp>/<variant>/<run_id>/ (results.jsonl, report.md,
failures/). Predict before you run: a real run refuses to start until
runs/experiments/<exp>/PREDICTIONS.md exists and is not the unfilled template
(evals/templates/PREDICTIONS_experiment.md). The model comes from AGENT_MODEL unless --model.
"""

from __future__ import annotations

import argparse
import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from kev_analyst import runner
from kev_analyst.config import get_settings
from kev_analyst.experiments import OVER_BUDGET, experiments

TEMPLATE = "PREDICTIONS_experiment.md"


def _run_evals():
    spec = importlib.util.spec_from_file_location("run_evals_module", ROOT / "scripts" / "run_evals.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def verify_implemented() -> bool:
    """Has the learner written the [ME] verify node yet?"""
    from kev_analyst.state import FinalAnswer
    from kev_analyst.verify import find_ungrounded

    try:
        find_ungrounded(FinalAnswer(answer="nothing to check"), "", "")
    except NotImplementedError:
        return False
    return True


def parse_args(argv=None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("experiment", nargs="?", help="experiment key, e.g. exp3-docstrings (see --list)")
    p.add_argument("--list", action="store_true", help="list the experiments and their variants")
    p.add_argument("--variant", action="append", help="run only this variant (repeatable)")
    p.add_argument("--model", default=None, help="the agent model (default AGENT_MODEL)")
    p.add_argument("--small-model", default=None, help="exp6: the smaller model (default qwen3:1.7b / haiku)")
    p.add_argument("--large-model", default=None, help="exp6: the larger model (default qwen3:4b-instruct / sonnet)")
    p.add_argument("--allow-large", action="store_true",
                   help="exp6: run models over the local 2-3 GB memory budget (qwen3:4b-instruct, ~3.2 GB)")
    p.add_argument("--agent", choices=("fake",), default=None,
                   help="fake = offline smoke test of the plumbing (no model, no gate, not a result)")
    p.add_argument("--k", type=int, default=None, help="trials per task (default: the experiment's)")
    p.add_argument("--limit", type=int, default=None, help="only the first N tasks")
    p.add_argument("--judge", choices=("none", "llm"), default="none")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--no-cache", action="store_true")
    return p.parse_args(argv)


def main(argv=None) -> int:
    args = parse_args(argv)
    model = args.model or get_settings().agent_model
    exps = experiments(model, args.small_model, args.large_model)
    if args.list or not args.experiment:
        for e in exps.values():
            print(f"{e.key:18} {e.title}\n{'':18} variable: {e.variable}; agent: {e.agent}; "
                  f"variants: {', '.join(e.variants)}\n{'':18} {e.note}\n")
        return 0
    if args.experiment not in exps:
        print(f"Unknown experiment {args.experiment!r}. Choose from: {', '.join(exps)}")
        return 2
    exp = exps[args.experiment]
    variants = [v for v in exp.variants if not args.variant or v in args.variant]
    fake = args.agent == "fake"
    k = args.k or exp.default_k

    print(f"# {exp.key}: {exp.title}\nOne variable: {exp.variable}. Baseline: {variants[0]}.\n{exp.note}\n")
    if not (args.dry_run or fake):
        runner.require_predictions(f"experiments/{exp.key}", TEMPLATE)

    run_evals = _run_evals()
    status = 0
    for name in variants:
        flags = list(exp.variants[name])
        if "--with-verify" in flags and not fake and not verify_implemented():
            print(f"## {name}: SKIPPED. It needs your [ME] verify node: implement "
                  "src/kev_analyst/verify.py (uv run pytest -m me -k verify), then re-run.\n")
            continue
        variant_model = exp.model_variants.get(name, model)
        if variant_model in OVER_BUDGET and not (args.allow_large or fake or args.dry_run):
            print(f"## {name}: SKIPPED. {variant_model} needs ~3.2 GB, over the 2-3 GB local budget. "
                  "Add --allow-large to run it anyway.\n")
            continue
        argv_v = ["--agent", "fake" if fake else exp.agent, "--k", str(k),
                  "--out-dir", f"runs/experiments/{exp.key}/{name}",
                  "--gate-phase", f"experiments/{exp.key}", "--gate-template", TEMPLATE, *flags]
        if exp.suite != "injection":
            argv_v += ["--suite", exp.suite]
        if not fake:
            argv_v += ["--model", variant_model, "--judge", args.judge]
        if fake and any(f in flags for f in ("--temperature", "--effort", "--with-verify", "--tools", "--prompt",
                                             "--structured")):
            # The scripted fake ignores these knobs; keep the run so the plumbing is exercised.
            argv_v = [a for a in argv_v if a not in ("--with-verify",)]
            argv_v = _drop_flag_values(argv_v, ("--temperature", "--effort"))
        if args.limit:
            argv_v += ["--limit", str(args.limit)]
        if args.dry_run:
            argv_v.append("--dry-run")
        if args.no_cache:
            argv_v.append("--no-cache")
        print(f"## {name}  (model {variant_model if not fake else 'fake:scripted'})\n"
              f"   run_evals.py {' '.join(argv_v)}")
        status = max(status, run_evals.main(argv_v))
        print()
    if not args.dry_run:
        print(f"Next: uv run python scripts/summarize_experiment.py {exp.key}"
              + (" --include-fake" if fake else ""))
    return status


def _drop_flag_values(argv: list[str], flags: tuple[str, ...]) -> list[str]:
    out, skip = [], False
    for a in argv:
        if skip:
            skip = False
            continue
        if a in flags:
            skip = True
            continue
        out.append(a)
    return out


if __name__ == "__main__":
    raise SystemExit(main())
