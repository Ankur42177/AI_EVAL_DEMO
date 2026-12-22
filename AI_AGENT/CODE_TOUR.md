# Code tour: see the learning in the code

Use this side by side with the learning site (`learning/index.html`) and the local explorer.
Start the explorer in one of two ways, then open http://127.0.0.1:8765/:

- `AI_AGENT/run_local.sh`: in the foreground (sync, build DB, tests, then serve; Ctrl+C stops it), or
- `./start.sh` / `./stop.sh` at the repo root: in the background (see `RUNNING_LOCALLY.md`).

For each idea there are three steps: **read** a few lines, **look for** one thing, **try it** with one
click or one command. Line numbers match Phase 0. If they drift, search for the function name.

## How a request flows

```
 Browser (explorer.html)
    │  GET /api/count?vendor=Microsoft&added_after=2024-01-01&added_before=2024-12-31
    ▼
 FastAPI  (src/kev_analyst/explorer.py)        ← thin wrapper, adds NO query logic
    │  calls count_kev(conn, vendor=..., ...)
    ▼
 queries.py  (src/kev_analyst/queries.py)      ← the ground truth: tools + graders use this too
    │  _where() builds ONE shared WHERE clause
    ▼
 SQLite, opened read-only  (data/kev.db)       ← rebuilt from data/kev_2026.12.09.json
```

Later phases add boxes, but the bottom two never change. That stability is the point.

---

## Phase 0: data and ground truth

Learning site: **Phase 0** (`learning/index.html#/phase/0`)

### 1. A frozen snapshot, pinned by a hash
- **Read:** `src/kev_analyst/db.py:19` (`SNAPSHOT_SHA256`) and `db.py:43` (`load_snapshot`).
- **Look for:** the loader *refuses* a modified file (`db.py:50`). Ground truth must never change silently.
- **Try it:** `uv run pytest tests/test_snapshot.py -v`. Watch `test_hash_guard_rejects_tampered_snapshot`.
- **Explorer:** the pills at the top of the page show `catalogVersion` and the sha256.
- **Why it matters:** an eval is an experiment. If the data moves between two runs, you can't tell whether
  your change helped. Details: `data/SNAPSHOT.md`.

### 2. Source vs derived artifact
- **Read:** `db.py:56` (`build_db`) and the `.gitignore` line `*.db`.
- **Look for:** the JSON is committed and the `.db` is not. The DB is rebuilt from the JSON every time.
- **Try it:** `rm data/kev.db && uv run python -m kev_analyst.db`. You get the same 1,819 rows back.
- **Java analogy:** JSON = Flyway migration in git, `.db` = the database it creates.

### 3. Read-only database (least privilege)
- **Read:** `db.py:88` (`connect`). Line 92 opens SQLite with `mode=ro`.
- **Look for:** nothing in the app *can* write, even by mistake or via a tricked model (prompt injection, Phase 5).
- **Try it:** `uv run pytest tests/test_queries.py -k read_only -v`.
- **Java analogy:** giving a reporting service a DB user with only `SELECT` grants.

### 4. Filter semantics, written down
- **Read:** the docstring at `src/kev_analyst/queries.py:8`, then `_where()` at `queries.py:53`.
- **Look for:** vendor is an *exact* match in any case (`COLLATE NOCASE`, `queries.py:66`). Product and keyword
  use *contains*. Dates are inclusive on both ends.
- **Try it (explorer):** the presets `vendor=Micro (exact match → 0)` and `vendor=microsoft (→ 394)`.
- **Try it (tests):** `uv run pytest tests/test_queries.py -k "vendor or date" -v`.
- **Why it matters:** if the grader used "contains" and the tool used "exact", every vendor question would fail.
  That is a **grader bug**, not an agent bug (Phase 4 teaches you to tell them apart).

### 5. One shared WHERE clause, so count == len(search)
- **Read:** `search_kev` (`queries.py:98`) and `count_kev` (`queries.py:119`). Both call `_where()`.
- **Look for:** there is no second copy of the filter logic that could drift.
- **Try it (explorer):** run any filter. The **Under the hood** panel shows the exact WHERE clause and params.
- **Try it (tests):** `uv run pytest tests/test_oracle.py -k unlimited -v`.

### 6. Ground truth computed by code, checked by a second implementation
- **Read:** `tests/test_oracle.py:14` (`py_filter`), a pure-Python re-implementation over the raw JSON.
- **Look for:** `test_sql_matches_python` (`test_oracle.py:62`) compares SQL vs Python on 17 filter combinations.
- **Try it:** `uv run pytest tests/test_oracle.py -v`.
- **Explorer:** the preset `Microsoft added in 2024 (expect 36)`. Nobody typed in "36"; code computed it.
- **Why it matters:** expected answers typed by hand get miscounted and go stale. Code answers regenerate
  from the snapshot. The risk is a bug shared by tool and grader, so we test the oracle against an
  independent implementation (**differential testing**).

### 7. Explicit NOT_FOUND vs INVALID_ID
- **Read:** `normalize_cve_id` (`queries.py:27`), `get_cve` (`queries.py:89`), and the endpoint
  `src/kev_analyst/explorer.py:101`.
- **Look for:** three distinct outcomes: `FOUND`, `NOT_FOUND` (well-formed, not in KEV), `INVALID_ID` (not a CVE ID).
- **Try it (explorer):** the three trap buttons: real `CVE-2021-44228`, fake `CVE-2099-12345`, malformed `cve 2021 44228`.
- **Why it matters:** a tool that returns an empty string leaves the model guessing, and guessing is how
  invented CVE IDs and dates happen. Phase 2 tools return these exact statuses.

### 8. Helpful errors instead of silent failures
- **Read:** `_check_date` (`queries.py:36`). Note the length check at line 43: Python's
  `date.fromisoformat("20240101")` would otherwise accept a date with no dashes.
- **Try it (explorer):** the preset `Bad date (→ 400 error)`. The message tells you the format to use.
- **Why it matters:** in Phase 2 this message goes back to the model as a tool error, so it can fix its own call.

### 9. The explorer itself
- **Read:** `src/kev_analyst/explorer.py`. Every endpoint is a few lines that call `queries.py`.
- **Look for:** `get_conn()` (`explorer.py:34`) is a FastAPI dependency. Tests swap it for a temp DB
  (`tests/test_explorer.py`). That's the same idea as a Spring `@Bean` replaced with `@MockBean`/`@TestConfiguration`.
- **Try it:** http://127.0.0.1:8765/docs (FastAPI's auto-generated OpenAPI UI, like springdoc's Swagger UI).

---

## Phases 1-2: the baseline, then the first agent (code ready, real runs need a key)

### 10. The questions compute their own answers
- **Read:** `evals/phase1_questions.py:43` (`build_questions`), and the trap guards at lines 71-75.
- **Look for:** `absent("CVE-2024-3094")`. Importing the module fails if a trap stops being a trap.
- **Try it:** `uv run python scripts/run_phase1.py --dry-run` prints every question with its
  computed expected answer, plus a cost estimate. Free, and no key needed.

### 11. Predict before you run, enforced
- **Read:** `src/kev_analyst/runner.py:36` (`require_predictions`).
- **Try it:** run `uv run python scripts/run_phase1.py` without predictions and read the refusal.

### 12. Cost: every token counted, hard budget stop
- **Read:** `src/kev_analyst/cost.py:43` (`CostTracker`); the price table and its source are at the top of the file.
- **Look for:** `BudgetExceeded`, and why an unknown model price raises instead of counting as $0.
- **Try it:** `uv run pytest tests/test_cost.py -v`.

### 13. Cache: re-runs are free, but trials stay independent
- **Read:** `src/kev_analyst/cache.py:29` (`cache_key`). The trial index and the model kwargs actually sent are in the key.
- **Try it:** `uv run pytest tests/test_cache.py tests/test_run_scripts.py -v`. The second run reports `usd: 0`.

### 14. Tools written for the model
- **Read:** `src/kev_analyst/tools.py:55-188`: docstrings, `Args:` descriptions, statuses, recovery hints.
- **Compare with:** `src/kev_analyst/tools_bad.py`: the same names, every rule broken.
- **Try it:** `uv run pytest tests/test_tools.py -v`, then in Python:
  `from kev_analyst.tools import search_kev; print(search_kev.invoke({"vendor": "Micro"}))`.

### 15. The agent loop
- **Read:** `src/kev_analyst/agent_v1.py:1-40` (`build_agent`) and `format_trajectory` (line 71).
- **Try it offline:** `uv run pytest tests/test_agent_v1.py -v`. A scripted fake model emits a
  tool call, the REAL tool runs against the snapshot, then the fake model answers.
- **Try it for real (needs a key):** `uv run python scripts/run_phase2.py --limit 3 --show 3`
  prints AIMessage(tool_calls) → ToolMessage → final answer.

### 16. Label hallucinations yourself
- **Read:** `scripts/label_phase1.py:31` (`auto_hint`). Hints flag CVE IDs that are not in KEV
  and expected values missing from the answer. **You** choose the label and the hallucination type.

## Phases 5 and 7: experiments, prompt injection, online eval, the flywheel

### 17. One variable at a time, as data
`src/kev_analyst/experiments.py`: the seven Phase 5 experiments. Each variant is just a list of
`run_evals.py` flags, and the first variant is the baseline. Look at how `exp4-sampling` changes
with the provider: Claude 5.5 rejects temperature, so Claude runs vary `effort` instead.
Try: `uv run python scripts/run_experiment.py --list`

### 18. The cache key carries every variant flag
`scripts/run_evals.py`, the `cache_key(...)` call inside the trial loop. If a flag were missing
from the key, the "treatment" could be served the baseline's cached answer, and the experiment
would compare a run with itself.

### 19. The prompt-injection fixture: the snapshot is never touched
`src/kev_analyst/injection.py`, `_poison` and `injected_tools`: a wrapper edits ONE record's
description on its way out of the tool. `returned_record_ids` is the key idea of defence (b):
a CVE counts only if a tool returned it as a `cve_id` field, not if it merely appears in text.
Try: `uv run python scripts/run_evals.py --agent fake --injection on --defence off`, then `--defence on`

### 20. Defences: probabilistic vs deterministic
`injection.py`: `DEFENCE_PROMPT_RULE` + `delimited_tools` (prompt level, lowers the odds) vs
`DefendedAgent` + `TicketProbe(guarded=True)` (code level, cannot be talked out of its rule).
`tests/test_injection.py` uses a deliberately gullible scripted model to show what (b) guarantees.

### 21. Online eval: grade a sample, after the response
`src/kev_analyst/api.py`, the `/ask` endpoint: `background.add_task(...)` runs after the response
is sent. `online_eval.py` checks only what needs no ground truth (cited CVEs came from tools; no
new facts after a NOT_FOUND). Try: `curl -s localhost:8000/online-eval/summary`

### 22. The code states the side effect, not the model
`service.py`, `after_decision_message`: after a human approves a ticket, the reply is built from
the tool result. A local model once said "requires human approval" about a ticket it had just created.

### 23. The flywheel: a bad trace becomes a test
`scripts/trace_to_task.py` writes into `evals/tasks_from_traces.py`. The expected value is a code
expression over the snapshot, never the model's answer.
Try: `uv run python scripts/trace_to_task.py --latest-flagged --dry-run`

### 24. A CVE ID in a search filter is answered exactly
`src/kev_analyst/tools.py:65`, `_cve_redirect`. A keyword search for a CVE ID matched a different
CVE that only mentions it, and qwen3:1.7b credited that entry's date (2 of 5 correct). A hint was
ignored (0 of 5); returning the exact `get_cve` result fixed it (10 of 10).
Try: `uv run python -c "from kev_analyst.tools import search_kev; print(search_kev.invoke({'keyword': 'CVE-2021-44228'}))"`

### 25. A grader false negative and its two-way test
`src/kev_analyst/graders.py:126`, the abstention patterns: "is not provided in the KEV catalog" was
missed. `tests/test_graders.py` checks both directions: phrasings that are abstentions, and answers
that contain a new fact and must stay answers.

### 26. The CI gate
`src/kev_analyst/eval_harness.py:359`, `gate_failures`, called at the end of `scripts/run_evals.py`.
`.github/workflows/ci.yml` runs the regression suite with `--min-pass-rate 0.65 --min-category-pass 0.5`.
Try: `uv run python scripts/run_evals.py --agent fake --suite regression --k 1 --min-pass-rate 0.99; echo $?`

### 27. The three former [ME] exercises: verify, groundedness, pass@k
Plain words first: one small piece of code finds every CVE ID, date and number in an answer, and
two callers use it. The verify node uses it inside the graph (fix it or abstain); the
groundedness grader uses it after the run (measure it).
- **Read:** `src/kev_analyst/claims.py:103` (`find_claims`, `unsupported`), then
  `src/kev_analyst/verify.py:43` (`find_ungrounded`, `verify_node`) and
  `src/kev_analyst/graders.py:73` (`grade_groundedness`, with the 4 design answers as comments).
  Then `src/kev_analyst/metrics.py:22` (`pass_at_k`, `pass_hat_k`).
- **Look for:** the `supported` dict in each caller. It is the only difference between them:
  verify never accepts a CVE ID from the question, the grader does.
- **Try it:** `uv run pytest -m me -v` (the former exercise tests, now part of every run), then
  `uv run python scripts/run_evals.py --agent fake --suite regression --k 2` and open the report:
  the groundedness and pass@k columns have numbers, not `n/a`.
- **Why it matters:** a check you run in production and a grader you run offline should agree,
  so they share code. Where they differ on purpose, it is written down.

## How this tour will grow

| Phase | New code to read | What you'll try in the explorer / terminal |
|---|---|---|
| 1 ✅ code | `scripts/run_phase1.py`, `evals/phase1_questions.py`, `cost.py`, `cache.py` | Compare its answers to the explorer's ground truth; label with `label_phase1.py` |
| 2 ✅ code | `tools.py`, `tools_bad.py`, `agent_v1.py`, `scripts/run_phase2.py` | The same FOUND / NOT_FOUND / error contract, now read by the model |
| 3 ✅ code | `graph.py`: StateGraph `agent → tools → verify`, `verify.py` | Step through a trajectory; see the verify node reject an ungrounded number |
| 4 ✅ code | `evals/`: tasks, graders, `metrics.py` (pass@k, pass^k) | Re-run one failing task; check the expected answer here |
| 5 ✅ code | `experiments.py`, `injection.py`, `scripts/run_experiment.py`, `summarize_experiment.py` | One variable per run; SUMMARY.md + tradeoff.svg |
| 6 | middleware + `create_ticket` + interrupt | Approve / edit / reject a ticket |
| 7 ✅ code | FastAPI `/ask` + Spring Boot `gateway/` + `online_eval.py` + `trace_to_task.py` | Call the agent through the gateway; read `/online-eval/summary`; harvest a flagged trace |

## Command cheat sheet

```bash
./run_local.sh                                   # everything: sync, build DB, tests, start explorer (foreground)
(cd .. && ./start.sh)                            # repo root script: explorer in the background
(cd .. && ./stop.sh)                             # stop it
uv run pytest -v                                 # all tests
uv run pytest tests/test_oracle.py -v            # the differential (oracle) test
uv run pytest -m me -v                           # the former [ME] exercises (verify, groundedness, pass@k)
uv run pytest tests/test_explorer.py -v          # the HTTP layer adds no logic of its own
uv run python -m kev_analyst.db                  # rebuild data/kev.db from the snapshot
uv run python scripts/run_phase1.py --dry-run    # Phase 1 questions + expected answers + cost (free)
uv run python scripts/run_phase2.py --dry-run    # Phase 2 agent run estimate (free)
uv run python scripts/run_phase2.py --limit 3 --show 3   # real agent trajectories (needs key + predictions)
uv run python scripts/label_phase1.py            # label the latest run by hand
uv run python scripts/run_experiment.py --list   # Phase 5: the seven experiments
uv run python scripts/run_evals.py --agent fake --injection on --defence on   # injection demo (free)
uv run python scripts/trace_to_task.py --latest-flagged --dry-run           # flywheel (needs online-eval data)
uv run uvicorn kev_analyst.explorer:app --host 127.0.0.1 --port 8765 --reload
```
