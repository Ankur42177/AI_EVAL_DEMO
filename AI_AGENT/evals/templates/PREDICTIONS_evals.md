# Phase 4 predictions: write these BEFORE the first real eval run

Copy to runs/evals/PREDICTIONS.md, replace every ___, then run scripts/run_evals.py.
You will compare these with report.md afterwards (and log both in EXPERIMENTS.md).

Agent under test: ___ (v1 / graph / graph + verify)   Model: ___   k: ___

1. Overall pass rate on the REGRESSION suite: ___ %   on the CAPABILITY suite: ___ %
2. The category with the LOWEST pass rate will be: ___   because: ___
3. The grader that fails most often will be (exact / abstention / trajectory / judge): ___
4. Gap between pass@k and pass^k on the capability suite: ___ points. Which category shows the biggest gap? ___
5. At least one task will fail because of a GRADER bug, not an agent bug: yes / no. My guess at which: ___
6. The LLM judge will say UNKNOWN on roughly ___ % of trials.
7. Total cost of this run: $___
