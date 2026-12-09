# EXPERIMENTS.md

Every experiment follows this format. **One variable changes per experiment.** Everything else
stays the same: snapshot, task suite, k, models, temperature, prompts, grader versions.

Ground truth: KEV snapshot `catalogVersion 2026.12.09`, sha256 `c1fef573…676853`.

---

## Template

### EXP-NN: <short name>
- **Date:**
- **Hypothesis:** <what we expect, and why>
- **Prediction (before running):** <your number, written before the run>
- **Single change:** <the one variable>
- **Held constant:** snapshot, suite version, k, agent model, judge model, temperature, …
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

_No experiments yet. The first is the Phase 1 raw-LLM baseline._
