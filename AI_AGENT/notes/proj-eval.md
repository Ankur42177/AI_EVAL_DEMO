# PROJ-EVAL notes (Phase 4 eval harness), for merging into LEARNING.md / CODE_TOUR.md

## What was built

| File | What |
|---|---|
| `evals/tasks.py` | 44 tasks, 8 categories, expected values computed from the snapshot at import; asserts keep traps honest |
| `src/kev_analyst/claims.py` | CVE ID / date / number extraction (shared by graders; documented limits) |
| `src/kev_analyst/graders.py` | (a) exact, (b) groundedness (implemented; was a [ME] stub), (c) abstention, (d) trajectory (+agentevals superset), (e) LLM faithfulness judge (openevals) |
| `src/kev_analyst/metrics.py` | `pass_at_k`, `pass_hat_k` (implemented; were [ME] stubs), formulas in docstrings |
| `src/kev_analyst/calibration.py` | agreement, Cohen's kappa, `compare()` (UNKNOWN excluded and counted) |
| `src/kev_analyst/eval_harness.py` | the `run(question, thread_id)` interface; V1Adapter, GraphAdapter, FakeAgent, FakeJudgeModel; grading, report, failure transcripts |
| `scripts/run_evals.py` | `--agent fake|v1|graph --suite --k --limit --judge none|fake|llm --with-verify --dry-run --no-cache --budget --effort` |
| `scripts/label_for_calibration.py` | blind hand-labelling of 20 stratified transcripts, then agreement + kappa + disagreements |
| `evals/templates/PREDICTIONS_evals.md`, `FAILURE_TRIAGE.md` | predict-before-run gate; agent/task/grader bug triage |
| tests | `test_tasks.py`, `test_graders.py`, `test_calibration.py`, `test_run_evals.py`; [ME]: `test_metrics_me.py`, `test_groundedness_me.py` |

## LEARNING.md material (Phase 4)

- **One grader, one property.** exact = "did it say the right thing", groundedness = "did it say only
  supported things", abstention = "did it refuse iff it should", trajectory = "did it look before it
  spoke", judge = "a second opinion on faithfulness". A blended score can't tell you which broke.
- **Grader bug caught while building:** expected string `"Known"` matched inside `"Unknown"` as a
  substring, so a wrong answer would have passed t04. Fix: whole-word matching, plus a regression test
  (`test_exact_known_does_not_match_unknown`). This is the canonical "grader bug" example for the triage lesson.
- **Abstention heuristic rule:** an abstention phrase plus a NEW date or number is still an answer
  ("not in KEV... added 2023-05-17" asserts a fabricated date). The structured `insufficient_evidence`
  flag from the Phase 3 graph overrides text heuristics.
- **Trajectory: outcome over path.** We use agentevals in *superset* mode with tool args ignored ("you
  must at least have called get_cve") plus a code rule "no new fact before the first tool result".
  Strict path matching fails correct runs that took another valid route.
- **"New" facts.** Restating the user's own CVE ID or year is not a claim; only facts not present in
  the question count (`claims.new_facts`).
- **Judge without forced tool_choice.** openevals' default structured output on a LangChain model is
  `function_calling`, which forces `tool_choice`; Claude Sonnet/Opus 5.5 reject that with HTTP 400. The
  judge passes `structured_output_kwargs={"method": "json_schema"}`.
- **Judge cost tracking.** openevals returns no usage, so `run_evals.py` wraps grading in
  `langchain_core.callbacks.get_usage_metadata_callback()` and charges judge tokens to the budget.
- **UNKNOWN is a feature.** The judge may answer UNKNOWN; it is excluded from pass rates AND from
  calibration agreement (and counted), so a judge can't look good by refusing to decide.
- **Kappa vs agreement.** Worked example in `tests/test_calibration.py`: a judge that always says PASS
  gets 90% agreement and kappa 0 when 90% of answers pass.
- **Suites.** regression = must pass every time (single-hop + safety traps; CI gate); capability =
  headroom (multi-hop, ambiguity, multi-turn, subtle false premises). Promote on pass^k == 1, never
  demote silently.
- **Derived numbers** (t19: "539 days") are correct but in no tool output: a deliberate false positive
  for a naive groundedness grader. The [ME] docstring asks the learner to decide how to handle it.
- **Cache + structured output.** Cached graph runs stash the structured answer on the last AIMessage
  (`additional_kwargs["kev_structured"]`) so a cache hit grades exactly like the live run.

## CODE_TOUR stops (Phase 4)

1. `evals/tasks.py` `build_tasks`: every expected value is a query call; the asserts at the top.
2. `src/kev_analyst/graders.py` `grade_exact` + `_has_phrase`: the Known/Unknown grader bug.
3. `graders.classify_response`: how "abstain" is decided; try `uv run pytest tests/test_graders.py -k abstention -v`.
4. `graders.grade_trajectory` docstring: why not strict path matching.
5. `eval_harness.FakeAgent`: a scripted agent using the real tools; try `uv run python scripts/run_evals.py --agent fake`.
6. `runs/evals/<run>/report.md` and `failures/*.md`: triage three failures with `evals/templates/FAILURE_TRIAGE.md`.
7. [ME] `metrics.py` and `graders.grade_groundedness`: `uv run pytest -m me tests/test_metrics_me.py tests/test_groundedness_me.py`.

## EXPERIMENTS.md suggestion (EXP-04 template)

Hypothesis: the v1 agent passes >= 80% of the regression suite but < 50% of capability; the largest
pass@k vs pass^k gap is in ambiguous/multi_turn. Change: none (baseline harness run).
Command: `uv run python scripts/run_evals.py --agent v1 --k 3`. Before/after: TBD.

## Notes for the parent

- `runner.require_predictions` calls `path.relative_to(PROJECT_ROOT)`; it raises ValueError (not the
  friendly SystemExit) if RUNS_DIR is outside the project (only happens in tests). My test roots
  PROJECT_ROOT in the sandbox instead of changing runner.py.
- `.gitignore` keeps `runs/*/PREDICTIONS.md` and `runs/*/labels.jsonl`; eval runs live one level deeper
  (`runs/evals/<run_id>/human_labels.jsonl`), so hand labels are NOT kept by git. If you want them
  committed, add `!AI_AGENT/runs/evals/*/` and `!AI_AGENT/runs/evals/*/human_labels.jsonl`.
- GraphAdapter targets `graph.build_graph(model, checkpointer, with_verify)` and `graph.ask(graph, q, thread_id)`
  as they exist now; `test_graph_adapter_multi_turn_memory` will flag it if that API changes.
- A local (Ollama) model with no price in `cost.PRICES_PER_MTOK` is charged $0 with a one-line warning.
