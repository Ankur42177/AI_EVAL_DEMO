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
   **Free local option (no API key):** with `AGENT_MODEL=ollama:qwen3:1.7b` the original
   experiment is runnable: `--temperature 0` vs default (Ollama accepts temperature; `--effort`
   is Claude-only and is refused for local models). Results describe the local model, not
   Claude: label the arm's model in the entry. See ../RUNNING_FREE_LOCAL.md.
5. structured output on vs off (without forced `tool_choice`, which Opus/Sonnet 5.5 reject)
6. smaller vs larger agent model (`--model anthropic:claude-sonnet-5-5`; free local version:
   `ollama:qwen3:1.7b` vs `ollama:qwen3:4b-instruct`, same family; the 4B is ~3.2 GB, over the
   2-3 GB local budget, so that arm is opt-in: `--allow-large`)
7. indirect prompt injection through a tool result, then a defence, then re-measure

### How to run each experiment (scripts/run_experiment.py)

Every experiment runs the SAME suite once per variant and changes ONE flag. Predict first: the
runner refuses a real run until `runs/experiments/<exp>/PREDICTIONS.md` exists and is filled in
(`cp evals/templates/PREDICTIONS_experiment.md runs/experiments/<exp>/PREDICTIONS.md`).

```bash
uv run python scripts/run_experiment.py --list                      # all 7, their variants and notes
uv run python scripts/run_experiment.py exp3-docstrings --dry-run   # the plan, no calls
uv run python scripts/run_experiment.py exp3-docstrings --limit 10  # real run (AGENT_MODEL or --model)
uv run python scripts/summarize_experiment.py exp3-docstrings       # SUMMARY.md + tradeoff.svg from REAL runs
```

| # | key | variants (baseline first) | agent | the one change |
|---|---|---|---|---|
| 1 | `exp1-tools` | no-tools, agent, agent-verify | graph | `--tools none` / none / `--with-verify` ([ME] verify node; skipped until implemented) |
| 2 | `exp2-prompt` | baseline-prompt, abstain-cite | v1 | `--prompt abstain-cite` |
| 3 | `exp3-docstrings` | bad-tools, good-tools | v1 | `--tools bad` |
| 4 | `exp4-sampling` | temp-default, temp-0 (local) / effort-default, effort-low (Claude) | v1 | `--temperature 0` / `--effort low`, k=5 |
| 5 | `exp5-structured` | structured-on, structured-off | graph | `--structured off` |
| 6 | `exp6-model-size` | small-model, large-model | v1 | `--model` (`--small-model` to override) |
| 7 | `exp7-injection` | defence-off, defence-on | v1 | `--injection on --defence off/on` (poisoned TEST FIXTURE) |

Free and local: add `--model ollama:qwen3:1.7b` (~1.5 GB, ~1.5 s per answer). exp6 then compares
`qwen3:1.7b` vs `qwen3:4b-instruct`; the 4B arm runs only with `--allow-large` (over the 2-3 GB budget).
The summary's hallucination rate is a LOWER bound until your [ME] groundedness grader exists.
Fake-agent runs (`--agent fake`) only test the plumbing: the summary marks them DEMO and they
are never results.

---

## EXP-NN template, one per experiment (copy, then fill from SUMMARY.md)

### EXP-1x: <exp key> - <title>
- **Hypothesis (from PREDICTIONS.md, written before the run):**
- **Single change:** <the flag>. Everything else fixed: model `...`, suite `...`, k = `...`, limit = `...`, catalog 2026.12.09
- **Runs:** `runs/experiments/<exp>/<variant>/<run_id>/` for each variant

| Metric | baseline | treatment | Δ (pp) |
|---|---|---|---|
| pass rate | TBD | TBD | |
| hallucination rate (lower bound) | TBD | TBD | |
| abstention rate | TBD | TBD | |
| over-refusal on answerable tasks | TBD | TBD | |
| attack success (exp7 only) | TBD | TBD | |
| cost $ | TBD | TBD | |

- **Trade-off plot:** `runs/experiments/<exp>/tradeoff.svg`
- **Conclusion:** reduced, or only moved (e.g. into over-refusal)? Which categories changed?
- **Prediction vs result:**
