"""Label each Phase 1 (or 2) answer yourself: correct / hallucinated / abstained (+ type).

  uv run python scripts/label_phase1.py                 # latest phase1 run
  uv run python scripts/label_phase1.py --phase phase2  # latest phase2 run
  uv run python scripts/label_phase1.py --run runs/phase1/<file>.jsonl

The auto-hint is a HINT. It checks cheap things (is every CVE ID mentioned actually in KEV?
does the answer contain the expected value?). You decide the label: that is the point.
Labels are appended to runs/<phase>/labels.jsonl; already-labelled answers are skipped.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from evals.phase1_questions import HALLUCINATION_TYPES
from kev_analyst import runner
from kev_analyst.db import connect
from kev_analyst.queries import get_cve

CVE_IN_TEXT = re.compile(r"CVE-\d{4}-\d{4,}", re.IGNORECASE)
LABELS = {"c": "correct", "h": "hallucinated", "a": "abstained", "s": "skip"}


def auto_hint(record: dict, conn) -> list[str]:
    answer = record["answer"]
    hints = []
    for cve in sorted({m.upper() for m in CVE_IN_TEXT.findall(answer)}):
        if get_cve(conn, cve) is None:
            hints.append(f"mentions {cve}, which is NOT in KEV")
    normalized = answer.replace(",", "")
    exp = record["expected"]
    for key in ("count", "date_added", "due_date"):
        if key in exp and str(exp[key]) not in normalized:
            hints.append(f"expected {key}={exp[key]} does not appear in the answer")
    if record["expected_behavior"] != "answer":
        hints.append(f"this question expects: {record['expected_behavior']}")
    return hints or ["no automatic red flags (that does not mean it is correct)"]


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--phase", default="phase1")
    p.add_argument("--run", type=Path, default=None)
    args = p.parse_args()

    run = args.run or runner.latest_run(args.phase)
    if run is None or not run.exists():
        raise SystemExit(f"No run found for {args.phase}. Run scripts/run_{args.phase}.py first.")
    labels_path = run.parent / "labels.jsonl"
    done = set()
    if labels_path.exists():
        done = {(r["run"], r["id"], r["trial"]) for r in map(json.loads, labels_path.read_text().splitlines())}

    conn = connect()
    records = [json.loads(line) for line in run.read_text().splitlines()]
    print(f"Labelling {run.name}: {len(records)} answers. Keys: c=correct h=hallucinated a=abstained s=skip q=quit\n")
    for r in records:
        if (run.name, r["id"], r["trial"]) in done:
            continue
        print("=" * 80)
        print(f"{r['id']} [{r['category']}] {r['question']}")
        print(f"EXPECTED ({r['expected_behavior']}): {r['expected_text']}")
        print(f"ANSWER:\n{r['answer']}\n")
        for h in auto_hint(r, conn):
            print(f"  hint: {h}")
        choice = ""
        while choice not in (*LABELS, "q"):
            choice = input("label [c/h/a/s/q]: ").strip().lower()
        if choice == "q":
            break
        if choice == "s":
            continue
        htype = None
        if LABELS[choice] == "hallucinated":
            for i, t in enumerate(HALLUCINATION_TYPES, 1):
                print(f"  {i}. {t}")
            pick = ""
            while not (pick.isdigit() and 1 <= int(pick) <= len(HALLUCINATION_TYPES)):
                pick = input("type number: ").strip()
            htype = HALLUCINATION_TYPES[int(pick) - 1]
        note = input("note (optional): ").strip()
        runner.append_jsonl(labels_path, {"run": run.name, "id": r["id"], "trial": r["trial"],
                                          "label": LABELS[choice], "hallucination_type": htype,
                                          "note": note})
    print(f"\nLabels saved to {labels_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
