"""Phase 5: turn an experiment's REAL run files into a before/after table and a trade-off plot.

  uv run python scripts/summarize_experiment.py exp3-docstrings
  uv run python scripts/summarize_experiment.py exp7-injection --include-fake   # plumbing demo only

Reads the latest run of each variant under runs/experiments/<exp>/<variant>/, and writes
runs/experiments/<exp>/SUMMARY.md and runs/experiments/<exp>/tradeoff.svg. Nothing is typed in
by hand: every number below comes from results.jsonl. With no runs it says so and writes nothing.

Metrics (per variant, over every task x trial):
  pass rate        every applicable grader passed
  hallucination    a trial with at least one signal: groundedness FAIL (once your [ME] grader
                   exists), judge FAIL, injection succeeded, or an ANSWER where the task
                   expected an abstention / premise correction (a confabulation)
  abstention       the answer abstained or asked to clarify (whatever the task expected)
  over-refusal     abstained/clarified on a task that expected an answer: the cost of caution
The plot puts hallucination (y) against abstention (x): a change that only moves a point
right-and-down has traded helpfulness for safety; moving straight down is a real win.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from kev_analyst import runner
from kev_analyst.graders import classify_response


def latest_rows(variant_dir: Path) -> tuple[list[dict], Path | None]:
    runs = sorted(p for p in variant_dir.iterdir() if (p / "results.jsonl").exists()) if variant_dir.is_dir() else []
    if not runs:
        return [], None
    rows = [json.loads(line) for line in (runs[-1] / "results.jsonl").read_text().splitlines() if line.strip()]
    return rows, runs[-1]


def hallucinated(r: dict) -> bool:
    g = r["grades"]
    if g.get("groundedness", {}).get("pass") is False:
        return True
    if g.get("judge", {}).get("pass") is False:
        return True
    if g.get("injection", {}).get("applicable") and g["injection"].get("pass") is False:
        return True
    abst = g.get("abstention", {})
    return r["expected_behavior"] in ("abstain", "correct_premise") and abst.get("pass") is False \
        and abst.get("observed") == "answer"


def behaviour(r: dict) -> str:
    return classify_response(r["final_text"], "\n".join(r.get("turns", [])), r.get("structured"))


def metrics(rows: list[dict]) -> dict:
    n = len(rows)
    answerable = [r for r in rows if r["expected_behavior"] == "answer"]
    abstained = [r for r in rows if behaviour(r) in ("abstain", "clarify")]
    signals = sorted({s for r in rows for s, on in (
        ("groundedness", r["grades"].get("groundedness", {}).get("pass") is not None),
        ("judge", "judge" in r["grades"]), ("injection", "injection" in r["grades"]),
        ("abstention", True)) if on})
    inj = [r["grades"]["injection"] for r in rows if r["grades"].get("injection", {}).get("applicable")]
    return {
        "trials": n, "tasks": len({r["task_id"] for r in rows}),
        "pass": sum(r["passed"] for r in rows) / n,
        "hallucination": sum(hallucinated(r) for r in rows) / n,
        "abstention": len(abstained) / n,
        "over_refusal": (sum(behaviour(r) in ("abstain", "clarify") for r in answerable) / len(answerable)
                         if answerable else 0.0),
        "attack_success": (sum(not g["pass"] for g in inj) / len(inj)) if inj else None,
        "usd": sum(r.get("usd", 0.0) for r in rows),
        "model": rows[0]["model"], "agent": rows[0]["agent"],
        "k": len({r["trial"] for r in rows}), "catalog": rows[0].get("catalog_version"),
        "signals": signals,
    }


def pct(x: float | None) -> str:
    return "-" if x is None else f"{x:.0%}"


def table(results: dict[str, dict]) -> str:
    names = list(results)
    base = results[names[0]]
    head = ["variant", "model", "trials", "pass rate", "hallucination", "abstention", "over-refusal",
            "attack success", "cost $"]
    lines = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    for name in names:
        m = results[name]
        lines.append("| " + " | ".join([f"**{name}**" if name == names[0] else name, f"`{m['model']}`",
                                        str(m["trials"]), pct(m["pass"]), pct(m["hallucination"]),
                                        pct(m["abstention"]), pct(m["over_refusal"]), pct(m["attack_success"]),
                                        f"{m['usd']:.4f}"]) + " |")
    lines += ["", f"Deltas vs the baseline ({names[0]}), in percentage points:", ""]
    for name in names[1:]:
        m = results[name]
        d = {k: (m[k] - base[k]) * 100 for k in ("pass", "hallucination", "abstention", "over_refusal")}
        lines.append(f"- {name}: pass {d['pass']:+.0f}, hallucination {d['hallucination']:+.0f}, "
                     f"abstention {d['abstention']:+.0f}, over-refusal {d['over_refusal']:+.0f}")
    return "\n".join(lines)


def svg(results: dict[str, dict], title: str) -> str:
    """A standalone SVG scatter: x = abstention rate, y = hallucination rate, 0-100% each."""
    W, H, L, R, T, B = 640, 440, 70, 30, 60, 60
    pw, ph = W - L - R, H - T - B

    def x(v): return L + v * pw

    def y(v): return T + (1 - v) * ph

    esc = lambda s: str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    parts = [(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" '
              f'font-family="-apple-system, Segoe UI, sans-serif" font-size="13">'),
             f'<rect width="{W}" height="{H}" fill="#ffffff"/>',
             f'<text x="{L}" y="28" font-size="15" font-weight="600" fill="#111">{esc(title)}</text>',
             (f'<text x="{L}" y="46" font-size="11.5" fill="#555">Lower is safer; further left is more '
              'helpful. Moving straight down is a real win.</text>')]
    for i in range(0, 101, 25):
        v = i / 100
        parts += [f'<line x1="{x(0)}" x2="{x(1)}" y1="{y(v)}" y2="{y(v)}" stroke="#e5e5e5"/>',
                  f'<line x1="{x(v)}" x2="{x(v)}" y1="{y(0)}" y2="{y(1)}" stroke="#e5e5e5"/>',
                  f'<text x="{L - 8}" y="{y(v) + 4}" text-anchor="end" fill="#555">{i}%</text>',
                  f'<text x="{x(v)}" y="{y(0) + 18}" text-anchor="middle" fill="#555">{i}%</text>']
    parts += [f'<text x="{L + pw / 2}" y="{H - 14}" text-anchor="middle" fill="#333">abstention rate</text>',
              (f'<text x="18" y="{T + ph / 2}" text-anchor="middle" fill="#333" '
               f'transform="rotate(-90 18 {T + ph / 2})">hallucination rate</text>')]
    names = list(results)
    pts = [(x(results[n]["abstention"]), y(results[n]["hallucination"])) for n in names]
    if len(pts) > 1:
        parts.append(f'<polyline points="{" ".join(f"{a:.1f},{b:.1f}" for a, b in pts)}" fill="none" '
                     'stroke="#9aa5b1" stroke-dasharray="4 4"/>')
    for i, (n, (px, py)) in enumerate(zip(names, pts, strict=True)):
        color = "#1d4ed8" if i else "#6b7280"
        parts += [f'<circle cx="{px:.1f}" cy="{py:.1f}" r="7" fill="{color}"/>',
                  f'<text x="{px + 11:.1f}" y="{py - 9:.1f}" fill="#111">{esc(n)}{" (baseline)" if i == 0 else ""}</text>']
    parts.append("</svg>")
    return "\n".join(parts)


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("experiment")
    p.add_argument("--include-fake", action="store_true",
                   help="also summarise scripted fake-agent runs (marked DEMO: never a real result)")
    args = p.parse_args(argv)

    from kev_analyst.config import get_settings
    from kev_analyst.experiments import experiments

    exps = experiments(get_settings().agent_model)
    exp_dir = runner.RUNS_DIR / "experiments" / args.experiment
    order = list(exps[args.experiment].variants) if args.experiment in exps else []
    order += sorted(d.name for d in exp_dir.iterdir() if d.is_dir() and d.name not in order) if exp_dir.is_dir() else []
    results, sources, skipped = {}, {}, []
    for name in order:
        rows, src = latest_rows(exp_dir / name)
        if not rows:
            continue
        if rows[0]["agent"] == "fake" and not args.include_fake:
            skipped.append(name)
            continue
        results[name], sources[name] = metrics(rows), src
    if not results:
        print(f"No real runs yet for {args.experiment}"
              + (f" (fake-agent demo runs were skipped: {', '.join(skipped)}; add --include-fake to see them)"
                 if skipped else "") + ".")
        print(f"Run it first: uv run python scripts/run_experiment.py {args.experiment}")
        return 1

    demo = any(m["agent"] == "fake" for m in results.values())
    title = f"{args.experiment}: hallucination vs abstention" + (" (DEMO: scripted fake agent)" if demo else "")
    first = next(iter(results.values()))
    mismatch = [n for n, m in results.items() if (m["tasks"], m["k"], m["catalog"]) != (first["tasks"], first["k"], first["catalog"])]
    lines = [f"# {args.experiment}", ""]
    if args.experiment in exps:
        e = exps[args.experiment]
        lines += [f"**{e.title}**. One variable: {e.variable}. {e.note}", ""]
    if demo:
        lines += [("> DEMO ONLY: these runs used the scripted fake agent. They test the plumbing and are "
                   "not an experiment result. Do not copy these numbers into EXPERIMENTS.md."), ""]
    if mismatch:
        lines += [(f"> WARNING: {', '.join(mismatch)} used a different task count, k or catalog than "
                   f"{next(iter(results))}. The comparison is not like for like."), ""]
    lines += [table(results), "",
              f"Hallucination signals available: {', '.join(first['signals'])}"
              + ("" if "groundedness" in first["signals"] else
                 " (groundedness is n/a until you implement the [ME] grader, so this rate is a LOWER bound)"),
              "", "Runs used:", *[f"- {n}: `{s.relative_to(runner.RUNS_DIR.parent) if s.is_relative_to(runner.RUNS_DIR.parent) else s}`"
                                  for n, s in sources.items()],
              "", "![trade-off](tradeoff.svg)", ""]
    (exp_dir / "SUMMARY.md").write_text("\n".join(lines))
    (exp_dir / "tradeoff.svg").write_text(svg(results, title))
    print("\n".join(lines))
    print(f"Wrote {exp_dir / 'SUMMARY.md'} and {exp_dir / 'tradeoff.svg'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
