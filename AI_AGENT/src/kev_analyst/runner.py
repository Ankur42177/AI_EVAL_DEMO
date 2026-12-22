"""Shared plumbing for experiment runs: CLI flags, the predict-before-run gate, output files.

Every run writes runs/<phase>/<timestamp>.jsonl (one line per question x trial) plus a
<timestamp>.summary.json with tokens, dollars and cache hits.
"""

from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path

from kev_analyst.db import PROJECT_ROOT

RUNS_DIR = PROJECT_ROOT / "runs"
TEMPLATES_DIR = PROJECT_ROOT / "evals" / "templates"


def parse_args(description: str, add_args=None) -> argparse.Namespace:
    """Shared flags; pass add_args(parser) to add phase-specific ones."""
    p = argparse.ArgumentParser(description=description)
    if add_args:
        add_args(p)
    p.add_argument("--limit", type=int, default=None, help="only the first N questions")
    p.add_argument("--trials", type=int, default=1, help="repeats per question (k)")
    p.add_argument("--model", default=None, help="override AGENT_MODEL, e.g. anthropic:claude-haiku-5-5 or ollama:qwen3:8b (free, local)")
    p.add_argument("--dry-run", action="store_true", help="print prompts + cost estimate; no API calls")
    p.add_argument("--no-cache", action="store_true", help="always call the model (costs money)")
    p.add_argument("--budget", type=float, default=None, help="override RUN_BUDGET_USD for this run")
    p.add_argument("--effort", default=None, choices=("low", "medium", "high", "xhigh", "max"),
                   help="Claude effort level (Phase 5 variance/quality experiment); default = model default")
    p.add_argument("--temperature", type=float, default=None,
                   help="sampling temperature, LOCAL ollama:* models only (Claude 5.5 rejects it)")
    return p.parse_args()


def require_predictions(phase: str, template_name: str | None = None) -> Path:
    """Predict-before-run: refuse to spend money until the learner has written a prediction.

    The point is calibration. If you never write the prediction down, you will remember having
    expected whatever happened.

    phase may be nested ("experiments/exp3-docstrings"): the file is runs/<phase>/PREDICTIONS.md.
    template_name defaults to PREDICTIONS_<phase>.md in evals/templates/.
    """
    path = RUNS_DIR / phase / "PREDICTIONS.md"
    template = TEMPLATES_DIR / (template_name or f"PREDICTIONS_{phase}.md")
    if not path.exists() or not path.read_text().strip():
        raise SystemExit(
            f"No predictions yet. Write them first:\n"
            f"  mkdir -p {_rel(path.parent)} && cp {_rel(template)} {_rel(path)}\n"
            f"  then fill in every answer and re-run."
        )
    if template.exists() and path.read_text().strip() == template.read_text().strip():
        raise SystemExit(f"{_rel(path)} is still the unfilled template. Fill it in first.")
    return path


def _rel(p: Path) -> Path:
    """Path relative to the project when possible (tests point RUNS_DIR at a temp dir)."""
    try:
        return p.relative_to(PROJECT_ROOT)
    except ValueError:
        return p


def new_run_paths(phase: str) -> tuple[Path, Path]:
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S_%fZ")  # microseconds: back-to-back runs never collide
    d = RUNS_DIR / phase
    d.mkdir(parents=True, exist_ok=True)
    return d / f"{stamp}.jsonl", d / f"{stamp}.summary.json"


def append_jsonl(path: Path, record: dict) -> None:
    with path.open("a") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")


def write_summary(path: Path, summary: dict) -> None:
    path.write_text(json.dumps(summary, indent=2))


def latest_run(phase: str) -> Path | None:
    files = sorted((RUNS_DIR / phase).glob("*Z.jsonl"))
    return files[-1] if files else None
