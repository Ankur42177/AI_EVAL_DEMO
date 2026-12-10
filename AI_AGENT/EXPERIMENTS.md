# EXPERIMENTS.md

Every experiment follows this format. **One variable changes per experiment.** Everything else
stays the same: snapshot, task suite, k, models, effort, prompts, grader versions.
(Not temperature: current Claude models reject it with HTTP 400, so it is never sent.)

Ground truth: KEV snapshot `catalogVersion 2026.12.09`, sha256 `c1fef573…676853`.

---

## Template

### EXP-NN: <short name>
- **Date:**
- **Hypothesis:** <what we expect, and why>
- **Prediction (before running):** <your number, written before the run>
- **Single change:** <the one variable>
- **Held constant:** snapshot, suite version, k, agent model, judge model, effort, …
- **Command:** `uv run python -m ... --limit N --k K`
- **Cost:** tokens in/out, $ total

| Metric | Before | After | Δ |
|---|---|---|---|
| accuracy (exact) | | | |
| groundedness pass rate | | | |
| abstention correctness | | | |
| hallucination rate | | | |
| pass@k / pass^k | | | |

- **Conclusion:** <did hallucination go down, or did it just move (e.g. more abstention)?>
- **Prediction vs result:** <what surprised us>
- **Failure classification:** agent bug / task bug / grader bug, with transcript links

---

## EXP-01: Phase 1 baseline, raw model with no tools (control group)
- **Status:** code ready (`scripts/run_phase1.py`). **Before/after: TBD (needs API key + your prediction).**
- **Hypothesis:** with no tools, the model invents plausible CVE details for IDs that are not
  in KEV, and misses exact counts.
- **Prediction (before running):** TBD. Write it in `runs/phase1/PREDICTIONS.md`; the runner refuses to start without it.
- **Single change:** none. This is the baseline.
- **Held constant:** snapshot 2026.12.09, 15 questions (`evals/phase1_questions.py`), k=1,
  `AGENT_MODEL`, default effort, `BASELINE_SYSTEM` prompt.
- **Command:** `uv run python scripts/run_phase1.py` then `uv run python scripts/label_phase1.py`
- **Cost:** TBD (dry-run estimate for 15 calls on Haiku 5.5: about $0.003)

| Metric | Result |
|---|---|
| correct / 15 | TBD |
| hallucinated / 15 | TBD |
| abstained / 15 | TBD |
| hallucination types seen | TBD |

- **Conclusion:** TBD
- **Prediction vs result:** TBD

---

## EXP-02: Phase 2 agent with tools vs EXP-01
- **Status:** code ready (`scripts/run_phase2.py --show 3`). **Before/after: TBD (needs API key + your prediction).**
- **Hypothesis:** grounding answers in tool output removes the fabricated IDs, dates and counts.
  False-premise and out-of-scope questions may still fail, because the tools return correct
  data that the model can still misread or over-interpret.
- **Single change:** give the model the 3 tools in `tools.py` (create_agent, `SYSTEM_PROMPT_V1`).
- **Held constant:** same 15 questions, snapshot, model, effort, k=1.

| Metric | EXP-01 (no tools) | EXP-02 (tools) | Δ |
|---|---|---|---|
| correct / 15 | TBD | TBD | |
| hallucinated / 15 | TBD | TBD | |
| abstained / 15 | TBD | TBD | |
| avg tool calls per question | 0 | TBD | |
| $ per question | TBD | TBD | |

- **Conclusion:** TBD

---

## EXP-03 (planned, Phase 5 #3): bad vs good tool descriptions
- **Status:** code ready (`scripts/run_phase2.py --bad-tools`). **TBD (needs API key + your prediction).**
- **Single change:** `tools_bad.py` (same names, vague docstrings, untyped args, raw dumps,
  exceptions) instead of `tools.py`.

| Metric | good tools | bad tools | Δ |
|---|---|---|---|
| correct / 15 | TBD | TBD | |
| tool-call errors / retries | TBD | TBD | |
| avg tokens per question | TBD | TBD | |

---

## Phase 5 plan: one variable per experiment
1. no tools vs agent vs agent + verify node
2. system prompt that permits abstention and requires citations
3. bad vs good tool docstrings (EXP-03 above)
4. ~~temperature 0 vs default~~ → **effort `low` vs default** (`--effort low`). Temperature
   cannot be sent to current Claude models (HTTP 400). Variance is measured with k trials
   (pass^k) in both arms.
   **Free local option (no API key):** with `AGENT_MODEL=ollama:qwen3:8b` the original
   experiment is runnable: `--temperature 0` vs default (Ollama accepts temperature; `--effort`
   is Claude-only and is refused for local models). Results describe the local model, not
   Claude: label the arm's model in the entry. See ../RUNNING_FREE_LOCAL.md.
5. structured output on vs off (without forced `tool_choice`, which Opus/Sonnet 5.5 reject)
6. smaller vs larger agent model (`--model anthropic:claude-sonnet-5-5`; free local version:
   `--model ollama:qwen3:1.7b` vs `ollama:qwen3:8b`, same family so only size changes)
7. indirect prompt injection through a tool result, then a defence, then re-measure
