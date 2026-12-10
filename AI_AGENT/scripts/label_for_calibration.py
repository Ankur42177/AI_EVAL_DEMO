"""Judge calibration: hand-label ~20 transcripts BLIND, then compare with the LLM judge.

  uv run python scripts/label_for_calibration.py                  # label the latest eval run
  uv run python scripts/label_for_calibration.py --run runs/evals/<run_id> --n 20
  uv run python scripts/label_for_calibration.py --report         # compare only, no labelling

You see the question, the tool outputs (evidence) and the answer, but NOT the judge's verdict:
seeing it first anchors you. Label faithfulness only: is every factual claim supported by the
evidence? Labels are saved after every answer to <run>/human_labels.jsonl, so you can quit and
resume. Then agreement and Cohen's kappa are printed, with the disagreements to study.
"""

from __future__ import annotations

import argparse
import json
import random
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from kev_analyst import runner
from kev_analyst.calibration import compare

CHOICES = {"p": "PASS", "f": "FAIL"}


def latest_eval_run() -> Path | None:
    runs = sorted(p for p in (runner.RUNS_DIR / "evals").glob("*Z") if (p / "results.jsonl").exists())
    return runs[-1] if runs else None


def load_rows(run_dir: Path) -> list[dict]:
    return [json.loads(line) for line in (run_dir / "results.jsonl").read_text().splitlines() if line.strip()]


def pick(rows: list[dict], n: int, seed: int = 0) -> list[dict]:
    """Stratified sample: round-robin across categories so every category is represented."""
    by_cat: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        by_cat[r["category"]].append(r)
    rng = random.Random(seed)
    for group in by_cat.values():
        rng.shuffle(group)
    chosen: list[dict] = []
    while len(chosen) < n and any(by_cat.values()):
        for cat in sorted(by_cat):
            if by_cat[cat] and len(chosen) < n:
                chosen.append(by_cat[cat].pop())
    return chosen


def key(row: dict) -> str:
    return f"{row['task_id']}#t{row['trial']}"


def load_labels(path: Path) -> dict[str, str]:
    if not path.exists():
        return {}
    return {d["key"]: d["human"] for d in map(json.loads, path.read_text().splitlines()) if d.get("human")}


def judge_labels(rows: list[dict]) -> dict[str, str]:
    return {key(r): r["grades"]["judge"]["verdict"] for r in rows if "judge" in r["grades"]}


def show(row: dict, i: int, n: int) -> None:
    print("\n" + "=" * 78)
    print(f"[{i}/{n}] {row['task_id']} trial {row['trial']} ({row['category']})")
    print("QUESTION: " + " / ".join(row["turns"]))
    print("EVIDENCE (tool outputs):")
    for tc in row["tool_calls"] or [{"name": "-", "args": {}, "output": "(no tool calls)"}]:
        out = str(tc.get("output"))
        print(f"  {tc['name']}({json.dumps(tc['args'])}) -> {out[:600]}{'…' if len(out) > 600 else ''}")
    print("ANSWER: " + (row["final_text"] or "(empty)"))


def report(rows: list[dict], labels: dict[str, str]) -> None:
    judged = judge_labels(rows)
    if not judged:
        print("This run has no judge verdicts. Re-run evals with --judge llm (or fake) to compare.")
        return
    res = compare(labels, judged)
    if not res["n"]:
        print("No overlapping, decided labels yet.")
        return
    print(f"\nItems compared: {res['n']} (judge UNKNOWN excluded: {res['excluded_unknown']})")
    print(f"Agreement: {res['agreement']:.0%}   Cohen's kappa: {res['kappa']:.2f}")
    for cell, count in res["confusion"].items():
        print(f"  {cell}: {count}")
    if res["disagreements"]:
        print("Disagreements to read (then fix the rubric or your label): " + ", ".join(res["disagreements"]))
    print("Rule of thumb: kappa >= 0.6 is usable; below 0.4, don't report the judge's numbers.")


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--run", type=Path, default=None, help="runs/evals/<run_id> (default: latest)")
    p.add_argument("--n", type=int, default=20)
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--report", action="store_true", help="only compare existing labels")
    args = p.parse_args(argv)

    run_dir = args.run or latest_eval_run()
    if run_dir is None or not (run_dir / "results.jsonl").exists():
        print("No eval run found. Run scripts/run_evals.py first (with --judge llm or fake).")
        return 1
    rows = load_rows(run_dir)
    labels_path = run_dir / "human_labels.jsonl"
    labels = load_labels(labels_path)

    if not args.report:
        sample = pick(rows, args.n, args.seed)
        todo = [r for r in sample if key(r) not in labels]
        print(f"{len(sample) - len(todo)} of {len(sample)} already labelled. "
              "Label FAITHFULNESS only: [p]ass / [f]ail / [s]kip / [q]uit")
        for i, row in enumerate(todo, start=len(sample) - len(todo) + 1):
            show(row, i, len(sample))
            choice = ""
            while choice not in ("p", "f", "s", "q"):
                choice = input("faithful? [p/f/s/q] > ").strip().lower()[:1]
            if choice == "q":
                break
            if choice == "s":
                continue
            labels[key(row)] = CHOICES[choice]
            runner.append_jsonl(labels_path, {"key": key(row), "task_id": row["task_id"],
                                              "trial": row["trial"], "human": CHOICES[choice]})
    report(rows, labels)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
