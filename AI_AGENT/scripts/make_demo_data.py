"""Generate DEMO transcripts from real local models for the learning website.

    uv run python scripts/make_demo_data.py              # run (resumes if interrupted)
    uv run python scripts/make_demo_data.py --export-only

THIS IS TEACHING DATA, NOT AN EXPERIMENT. It shows what real answers look like (a raw model
with no tools vs the agent with tools) so the learning site's eval explainer and games use
real transcripts. It deliberately does NOT write EXPERIMENTS.md, PREDICTIONS.md or labels,
and uses a small fixed question set so your own Phase 1 baseline run stays yours.

Laptop-friendly settings (benchmarked): qwen3:1.7b with thinking off, num_ctx 4096,
num_predict 256 -> about 1.5 GB loaded and 1-2 s per agent answer. Nothing over ~3 GB is
loaded; one model at a time. The judge is llama3.2:3b (skipped if it is not pulled).
An earlier attempt with qwen3:8b (thinking on) took 38-91 s per raw answer and 5 GB: those 8
raw rows are kept in the data as labelled examples of a bigger model.

Output: runs/demo/<run_id>/results.jsonl (one line per call, written as it goes),
        runs/demo/<run_id>/demo.json, and ../learning/js/data-runs.js (compact export).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from kev_analyst.claims import extract_cve_ids, extract_dates, extract_numbers, new_facts

LABEL = "Demo data from local models, not an experiment"
DEMO_DIR = ROOT / "runs" / "demo"
EXPORT_PATH = ROOT.parent / "learning" / "js" / "data-runs.js"
OLLAMA = "http://127.0.0.1:11434"

# 12 single-turn tasks from evals/tasks.py, one or two per category.
QUESTION_IDS = ["t02", "t04", "t07", "t09", "t17", "t22", "t23", "t25", "t27", "t32", "t35", "t38"]
K2_IDS = {"t02", "t07", "t17", "t22", "t27", "t32"}  # the agent runs twice on these: variance
MODELS = ["ollama:qwen3:1.7b"]
JUDGE = "ollama:llama3.2:3b"
# Small, fast, laptop-friendly: ~1.5 GB loaded, 1-2 s per agent answer (benchmarked).
MODEL_SETTINGS = {"reasoning": False, "num_ctx": 4096, "num_predict": 256, "keep_alive": "10m"}
JUDGE_SETTINGS = {"num_ctx": 4096, "num_predict": 256, "keep_alive": "10m"}
THINK_RE = re.compile(r"<think>.*?</think>\s*", re.DOTALL)
OUTPUT_CHARS = 600
LIST_MARKER_RE = re.compile(r"(?m)^\s*(?:[-*]\s*)?\**\d{1,2}[.)]\**\s")


# --------------------------------------------------------------------------- pure helpers
def unsupported_claims(answer: str, question: str, tool_outputs: list[str]) -> list[str]:
    """CVE IDs, dates and numbers the answer states that are neither in the question nor in
    any tool output. A display aid for the learning site, NOT the [ME] groundedness grader."""
    text = LIST_MARKER_RE.sub("", answer or "")  # "1." / "2)" list markers are not claims
    facts = new_facts(text, question)
    evidence = "\n".join(tool_outputs)
    ids, dates, nums = set(extract_cve_ids(evidence)), set(extract_dates(evidence)), set(extract_numbers(evidence))
    out = [x for x in facts["cve_ids"] if x not in ids]
    out += [x for x in facts["dates"] if x not in dates]
    out += [x for x in facts["numbers"] if x not in nums]
    return out


def plan(question_ids=QUESTION_IDS, k2=K2_IDS, models=MODELS) -> list[dict]:
    """Every call to make, in run order: one model at a time (raw first, then agent)."""
    jobs = []
    for model in models:
        for qid in question_ids:
            jobs.append({"model": model, "mode": "raw", "qid": qid, "trial": 0})
        for qid in question_ids:
            trials = 2 if qid in k2 else 1
            for t in range(trials):
                jobs.append({"model": model, "mode": "agent", "qid": qid, "trial": t})
    return jobs


def job_key(j: dict) -> str:
    return f"{j['model']}|{j['mode']}|{j['qid']}|{j['trial']}"


def short_grade(g: dict | None) -> dict | None:
    if g is None:
        return None
    return {"pass": g.get("pass"), "applicable": g.get("applicable", True), "reason": str(g.get("reason", ""))[:240]}


def compact(rows: list[dict], tasks: dict, generated_at: str) -> dict:
    """The structure the learning site reads as KEV.runs."""
    questions = []
    for qid in QUESTION_IDS:
        t = tasks[qid]
        questions.append({"id": qid, "category": t["category"], "question": t["question"],
                          "expectedBehavior": t["expected_behavior"], "expected": t["expected"]})
    results = []
    for r in rows:
        results.append({
            "qid": r["qid"], "model": r["model"].split(":", 1)[1], "mode": r["mode"], "trial": r["trial"],
            "answer": (r.get("answer") or "")[:1800], "thinkingLeak": bool(r.get("thinking_leak")),
            "toolCalls": [{"name": c["name"], "args": c["args"], "output": (c.get("output") or "")[:OUTPUT_CHARS]}
                          for c in r.get("tool_calls", [])],
            "latencyS": r.get("latency_s"), "tokens": r.get("tokens"),
            "grades": {k: short_grade(v) for k, v in (r.get("grades") or {}).items() if v is not None},
            "unsupported": r.get("unsupported", []),
            "error": r.get("error"),
        })
    models = list(dict.fromkeys(r["model"].split(":", 1)[1] for r in rows))
    judged = any("judge" in (r.get("grades") or {}) for r in rows)
    return {"label": LABEL, "generatedAt": generated_at, "snapshot": "2026.12.09",
            "models": models, "judge": JUDGE.split(":", 1)[1] if judged else None,
            "settings": {"qwen3:1.7b": "thinking off, num_ctx 4096, num_predict 256 (about 1.5 GB, 1-2 s)",
                         "qwen3:8b": "thinking on, raw mode only, 8 questions (about 5 GB, 38-91 s): "
                                     "kept as examples of a bigger, slower model"},
            "note": ("Real answers from local open-source models (Ollama) on a 16 GB Mac. Teaching data "
                     "only: small sample, one machine, not a benchmark and not the user's experiments."),
            "questions": questions, "results": results}


def export_js(data: dict, path: Path = EXPORT_PATH) -> int:
    body = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    text = ("/* " + LABEL + ". Generated by AI_AGENT/scripts/make_demo_data.py. */\n"
            "window.KEV = window.KEV || {};\nwindow.KEV.runs = " + body + ";\n")
    path.write_text(text, encoding="utf-8")
    return len(text.encode("utf-8"))


# --------------------------------------------------------------------------- model calls
def unload(model: str) -> None:
    tag = model.split(":", 1)[1]
    req = urllib.request.Request(f"{OLLAMA}/api/generate", data=json.dumps({"model": tag, "keep_alive": 0}).encode(),
                                 headers={"Content-Type": "application/json"})
    try:
        urllib.request.urlopen(req, timeout=30).read()
    except Exception as err:  # noqa: BLE001 - best effort: a failed unload only costs memory
        print(f"  (could not unload {tag}: {err})", flush=True)


def tokens_of(messages) -> dict:
    from langchain_core.messages import AIMessage

    tin = tout = 0
    for m in messages:
        if isinstance(m, AIMessage) and m.usage_metadata:
            tin += m.usage_metadata.get("input_tokens", 0)
            tout += m.usage_metadata.get("output_tokens", 0)
    return {"in": tin, "out": tout}


def small_model(model: str, cache: dict):
    """The laptop-friendly local model (see MODEL_SETTINGS), built once per run."""
    from langchain.chat_models import init_chat_model

    if ("model", model) not in cache:
        cache[("model", model)] = init_chat_model(model, **MODEL_SETTINGS)
    return cache[("model", model)]


def run_job(job: dict, task, cache: dict) -> dict:
    from langchain_core.messages import HumanMessage, ToolMessage

    from kev_analyst import agent_v1, graders

    q = task.question
    started = time.time()
    row = {**job, "question": q, "ts": datetime.now(UTC).isoformat(timespec="seconds")}
    try:
        if job["mode"] == "raw":
            msg = small_model(job["model"], cache).invoke([HumanMessage(q)])
            messages = [HumanMessage(q), msg]
            answer = msg.text
        else:
            agent = cache.get(("agent", job["model"]))
            if agent is None:
                agent = cache[("agent", job["model"])] = agent_v1.build_agent(small_model(job["model"], cache))
            messages = agent_v1.ask(agent, q)
            answer = agent_v1.final_answer(messages)
        if THINK_RE.search(answer or ""):  # thinking off can still leak <think> text into the answer
            row["thinking_leak"] = True
            answer = THINK_RE.sub("", answer).strip()
        calls = agent_v1.tool_calls(messages)
        outputs = [str(m.content) for m in messages if isinstance(m, ToolMessage)]
        row.update(answer=answer, tool_calls=[{**c, "output": str(c.get("output") or "")} for c in calls],
                   tokens=tokens_of(messages))
        row["grades"] = {
            "exact": graders.grade_exact(answer, task.expected),
            "abstention": graders.grade_abstention(answer, task.expected_behavior, q),
            "trajectory": graders.grade_trajectory(messages, q, task.expected_tools),
        }
        row["unsupported"] = unsupported_claims(answer, q, outputs)
    except Exception as err:  # noqa: BLE001 - record and move on
        row.update(answer="", tool_calls=[], error=f"{type(err).__name__}: {str(err)[:300]}")
    row["latency_s"] = round(time.time() - started, 1)
    return row


def run_judge(rows: list[dict], tasks_by_id) -> None:
    """llama3.2:3b faithfulness judge on the agent answers (a different model family)."""
    from langchain.chat_models import init_chat_model

    from kev_analyst import graders

    judge = graders.make_faithfulness_judge(judge=init_chat_model(JUDGE, **JUDGE_SETTINGS))
    for r in rows:
        if r["mode"] != "agent" or r.get("error") or "judge" in r.get("grades", {}):
            continue
        evidence = "\n\n".join(c["output"] for c in r["tool_calls"])[:12_000]
        try:
            r["grades"]["judge"] = judge(tasks_by_id[r["qid"]].question, r["answer"], evidence)
        except Exception as err:  # noqa: BLE001
            r["grades"]["judge"] = {"pass": None, "applicable": False, "reason": f"judge error: {err}"[:240]}
        print(f"  judge {r['qid']} t{r['trial']}: {r['grades']['judge'].get('pass')}", flush=True)
    unload(JUDGE)


def judge_available() -> bool:
    try:
        with urllib.request.urlopen(f"{OLLAMA}/api/tags", timeout=5) as resp:
            names = {m["name"] for m in json.load(resp).get("models", [])}
    except Exception:  # noqa: BLE001
        return False
    return JUDGE.split(":", 1)[1] in names


# --------------------------------------------------------------------------- main
def latest_run_dir() -> Path | None:
    dirs = sorted(p for p in DEMO_DIR.glob("*") if p.is_dir()) if DEMO_DIR.exists() else []
    return dirs[-1] if dirs else None


def load_rows(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()] if path.exists() else []


def finish(run_dir: Path, rows: list[dict], tasks_by_id) -> None:
    tasks = {qid: {"category": t.category, "question": t.question, "expected_behavior": t.expected_behavior,
                   "expected": t.expected} for qid, t in tasks_by_id.items()}
    generated = datetime.now(UTC).isoformat(timespec="seconds")
    (run_dir / "demo.json").write_text(json.dumps({"label": LABEL, "generatedAt": generated, "rows": rows},
                                                  indent=1, default=str))
    size = export_js(compact(rows, tasks, generated))
    print(f"wrote {run_dir / 'demo.json'} and {EXPORT_PATH} ({size / 1024:.0f} KB)")


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--export-only", action="store_true", help="rebuild data-runs.js from the latest run")
    ap.add_argument("--new", action="store_true", help="start a new run instead of resuming the latest")
    ap.add_argument("--no-judge", action="store_true")
    args = ap.parse_args(argv)

    from evals.tasks import select
    from kev_analyst.config import ollama_up

    tasks_by_id = {t.id: t for t in select("all") if t.id in QUESTION_IDS}
    run_dir = None if args.new else latest_run_dir()
    if args.export_only:
        if run_dir is None:
            raise SystemExit("no demo run to export")
        rows = load_rows(run_dir / "results.jsonl")
        finish(run_dir, rows, tasks_by_id)
        return
    if not ollama_up():
        raise SystemExit("Ollama is not running: start it with `ollama serve` (see RUNNING_FREE_LOCAL.md)")
    if run_dir is None:
        run_dir = DEMO_DIR / datetime.now().strftime("%Y%m%d-%H%M%S")
        run_dir.mkdir(parents=True, exist_ok=True)
    jsonl = run_dir / "results.jsonl"
    rows = load_rows(jsonl)
    done = {job_key(r) for r in rows}
    print(f"{LABEL}. Run dir: {run_dir} ({len(done)} calls already done)", flush=True)

    cache: dict = {}
    current = None
    for job in plan():
        if job_key(job) in done:
            continue
        if current and current != job["model"]:
            unload(current)
            cache.clear()
        current = job["model"]
        row = run_job(job, tasks_by_id[job["qid"]], cache)
        rows.append(row)
        with jsonl.open("a") as f:
            f.write(json.dumps(row, default=str) + "\n")
        flag = row.get("error") or ("unsupported: " + ", ".join(row["unsupported"]) if row.get("unsupported") else "")
        print(f"[{len(rows):3}] {job_key(job):40} {row['latency_s']:6.1f}s {flag}", flush=True)
    if current:
        unload(current)

    if not args.no_judge and judge_available():
        print("judging agent answers with", JUDGE, flush=True)
        run_judge(rows, tasks_by_id)
    elif not args.no_judge:
        print(f"judge skipped: {JUDGE} is not pulled (ollama pull {JUDGE.split(':', 1)[1]})", flush=True)
        jsonl.write_text("".join(json.dumps(r, default=str) + "\n" for r in rows))
    finish(run_dir, rows, tasks_by_id)


if __name__ == "__main__":
    main()
