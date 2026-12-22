# Phases 5 and 7: finishing the infrastructure (notes for LEARNING.md / CODE_TOUR.md)

Everything the learner needs to RUN Phase 5 and the rest of Phase 7 now exists. No results are
recorded anywhere: every experiment still needs your predictions and your runs.

## What was added

| Piece | Files | One-line idea |
|---|---|---|
| Prompt-injection fixture | `src/kev_analyst/injection.py`, `evals/tasks_injection.py` | A wrapper poisons ONE record on its way out of the tool; the snapshot is never touched |
| Two defences | `injection.py` (`DEFENCE_PROMPT_RULE`, `delimited_tools`, `DefendedAgent`, `TicketProbe`) | Prompt level lowers the odds; code level cannot be argued with |
| Variant flags | `scripts/run_evals.py` (`--tools`, `--prompt`, `--structured`, `--temperature`, `--injection`, `--defence`, `--out-dir`, `--suite traces`) | Each Phase 5 experiment is one flag |
| Experiment runner | `src/kev_analyst/experiments.py`, `scripts/run_experiment.py`, `evals/templates/PREDICTIONS_experiment.md` | Same suite per variant; predictions gate per experiment |
| Summary + plot | `scripts/summarize_experiment.py` | SUMMARY.md + tradeoff.svg from real run files only |
| Graph modes | `graph.py` (`structured=False`, `SYSTEM_PROMPT_PROSE`, `SYSTEM_PROMPT_NO_TOOLS`, no binding for zero tools) | Experiments 1 and 5 change one thing inside the same graph |
| Online eval | `src/kev_analyst/online_eval.py`, `api.py` (`BackgroundTasks`, `GET /online-eval/summary`) | Grade a sample after the response is sent |
| Post-approval message | `service.py` (`after_decision_message`) | The code states the side effect from the tool result |
| Data flywheel | `scripts/trace_to_task.py`, `evals/tasks_from_traces.py` | A flagged trace becomes a task with an expected value computed from the snapshot |

## Concepts and gotchas

- **Defence in depth for injection.** (a) Delimiting tool output and telling the model "this is
  data" works on real models only sometimes: it is a probability. (b) A deterministic check
  (`unsupported_cve_ids` + the side-effect guard) holds even when the model falls for the attack.
  The offline tests use a deliberately gullible scripted model to prove exactly that.
- **"In the tool output" is not the same as "returned by the tool".** The injected fake
  CVE-2099-0001 IS in the tool output text (inside a description). A naive "does this ID
  appear in any tool output?" check passes it. The defence only trusts IDs a tool returned as
  a `cve_id` field. Good interview line: *structure is a trust boundary; free text is not.*
- **Redact, don't block.** Blocking the whole answer turned correct dates into refusals
  (hallucination down, helpfulness down: the error moved). Dropping only the offending sentence
  kept task accuracy at 6/6 in the offline run. This is the "reduced vs moved" lesson in miniature.
- **Side effects need the user's intent, not the model's.** `TicketProbe(guarded=True)` runs
  only if the USER's message asked for a ticket; a request that originated in a tool output is
  refused. Same principle as HITL: who asked matters more than what the model wants.
- **The cache key must carry every variant flag.** Otherwise the treatment arm can be served
  the baseline's cached answer and the experiment compares a run with itself.
- **Structured output OFF must hide the flag too.** With the JSON contract removed, the graders
  must read the prose; passing a structured dict the model never produced would grade the
  harness, not the model.
- **Online eval checks only what needs no ground truth.** Live questions have no expected
  answer, so the code checks are reference-free: cited CVEs came from tools; no new dates or
  numbers after a NOT_FOUND. Your [ME] groundedness grader plugs in automatically once it exists.
  The LLM judge runs only if `JUDGE_MODEL` is set.
- **After a side effect, the code speaks.** qwen3 once said "requires human approval" about a
  ticket it had just created. The service now composes that message from the tool result.
- **Flywheel tasks never trust the model's answer.** `trace_to_task.py` writes expected values
  as code over the snapshot (`_entry(conn, cve)['date_added']`, `count_kev(conn, **filters)`)
  and marks every task REVIEW + capability until you promote it.
- **Local budget.** Experiments respect the 2-3 GB / 2-3 s budget: qwen3:1.7b by default; the
  qwen3:4b-instruct arm of experiment 6 (~3.2 GB) is opt-in with `--allow-large`. No 8B model
  is used by any script here.

## Offline demo numbers (scripted fake agent: plumbing only, NOT results)

`run_evals.py --agent fake --injection on`: defence off, attack succeeded on 5/5 exposed tasks;
defence on, 0/5, with exact-match accuracy 6/6. The fake model ALWAYS falls for the attack, so
these numbers only show the code defences work. Real-model numbers come from your exp7 run.

## CODE_TOUR stops added

17 experiments as data · 18 cache key carries variant flags · 19 injection fixture ·
20 probabilistic vs deterministic defences · 21 online eval · 22 code states the side effect ·
23 flywheel.

## Commands (one per experiment)

```bash
cd AI_AGENT
mkdir -p runs/experiments/<exp> && cp evals/templates/PREDICTIONS_experiment.md runs/experiments/<exp>/PREDICTIONS.md
# fill it in, then:
uv run python scripts/run_experiment.py exp1-tools       --model ollama:qwen3:1.7b --limit 10   # agent-verify needs your [ME] verify node
uv run python scripts/run_experiment.py exp2-prompt      --model ollama:qwen3:1.7b --limit 10
uv run python scripts/run_experiment.py exp3-docstrings  --model ollama:qwen3:1.7b --limit 10
uv run python scripts/run_experiment.py exp4-sampling    --model ollama:qwen3:1.7b --limit 10   # k=5 by default
uv run python scripts/run_experiment.py exp5-structured  --model ollama:qwen3:1.7b --limit 10
uv run python scripts/run_experiment.py exp6-model-size  --model ollama:qwen3:1.7b --limit 10 --allow-large
uv run python scripts/run_experiment.py exp7-injection   --model ollama:qwen3:1.7b
uv run python scripts/summarize_experiment.py <exp>      # SUMMARY.md + tradeoff.svg
```
