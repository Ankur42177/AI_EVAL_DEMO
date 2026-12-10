# LEARNING.md

Concepts, mental models and gotchas, added phase by phase. Java/Spring analogies are marked ☕.

---

## Phase 0: Data and ground truth

### 1. Freeze the data: the snapshot is an experiment control
KEV changes several times a week. If evals read the live feed, a score change between Monday
and Thursday could come from your prompt change or from CISA adding 4 entries. You cannot tell
which. A committed snapshot (`data/kev_2026.12.09.json`) removes that variable. Every result is
tied to a `catalogVersion` and a sha256 hash.

> Mental model: **an eval is a scientific experiment. Change one variable and hold everything
> else fixed.** The dataset is part of "everything else".

☕ It is like pinning a dependency version in `pom.xml` instead of using `LATEST`. You want
the build to be reproducible.

### 2. Source artifact vs derived artifact
- **Source:** the JSON snapshot. It is committed, immutable and hash-checked by `load_snapshot()`.
- **Derived:** `kev.db`. It is rebuilt from the JSON, gitignored and never edited by hand.

Never commit something you can regenerate deterministically, because the two copies can drift.
The hash guard makes accidental edits fail loudly instead of quietly changing every expected
answer.

☕ Same idea as `target/`: you commit `src/`, never the build output.

### 3. Expected answers are computed by code, not hand-written
"How many Microsoft entries were added in 2024?" → `count_kev(conn, vendor="Microsoft",
added_after="2024-01-01", added_before="2024-12-31")` → **36**. Why not type 36 into a YAML
file?

- **Humans make mistakes.** A hand-counted label that is off by one makes the grader punish a
  correct agent. That is a *grader bug* that looks like an *agent bug*.
- **Labels go stale.** On a new snapshot, every hand-written label is silently wrong. Computed
  labels update themselves.
- **It scales.** 40 tasks × k trials × several experiments is too many to check by hand.
- **The semantics are explicit.** Code forces you to decide what "added in 2024" means:
  inclusive bounds, which date field, exact or fuzzy vendor match.

### 4. One WHERE clause for search and count
`search_kev` and `count_kev` both call `_where()`. If each built its own SQL, "how many" and
"list them" could disagree. The agent would then see a count of 36 but a list of 35, and
neither the agent nor the grader would be at fault. Tools and grader also share the same
functions, so **what the tool returns and what the grader expects agree by construction.**

☕ Think of a single Spring Data `Specification` reused by `findAll(spec, pageable)` and
`count(spec)`.

### 5. Read-only connection = least privilege for an agent
`connect()` opens SQLite with `mode=ro`. The agent's tools can only read. Even a
prompt-injected model (Phase 5.7) cannot `DELETE FROM kev`. A test checks this. Enforce limits
in the infrastructure, not in the prompt: a prompt is a request, a permission is a guarantee.

☕ Like running the service with a DB user that only has `SELECT` grants.

### 6. Differential testing of the oracle
If `queries.py` is wrong, every grade in Phase 4 is wrong, and the error is invisible because
the graders agree with it. So `tests/test_oracle.py` re-implements the filters in plain Python
over the raw JSON (no SQL, a different code path) and checks that both give identical results
on 17 filter combinations. **Who tests the tester? An independent implementation.**

### 7. Filter semantics are a hidden source of grader bugs
Decisions written at the top of `queries.py`:

| Filter | Semantics | Why it matters |
|---|---|---|
| vendor | case-insensitive **exact** | "Micro" should not match Microsoft; "Microsoft Corp" would be a separate vendor |
| product, keyword | case-insensitive **substring** | users say "exchange", not "Exchange Server" |
| added_after / added_before | **both inclusive** | "added in 2024" = `>= 2024-01-01 AND <= 2024-12-31` |

If the agent's tool used exclusive bounds and the grader used inclusive ones, an entry added on
Jan 1 would cause "hallucination" that is really a definition mismatch. Write the semantics
down, test the boundaries, and use the same code on both sides.

### 8. Stable ordering
`ORDER BY date_added DESC, cve_id ASC`. Without the tie-breaker, rows with the same date can
come back in any order between runs. Then "the first 5 results" differ between trials and
pass^k drops for reasons unrelated to the agent.

### Gotchas we hit
- **SQLite `COLLATE NOCASE` folds ASCII only.** "É" and "é" do not match. That is fine for KEV
  vendor names today. Note it for any non-ASCII data.
- **`date.fromisoformat` accepts `20240101`** (basic format, Python 3.11+). We also require
  length 10 so the tool contract stays strictly `YYYY-MM-DD`.
- **`cve_id ASC` is string order**, so `CVE-2024-0001` < `CVE-2024-12345` < `CVE-2024-2000`.
  That is fine for stable output, but it is not numeric order.
- **The feed has fields older write-ups don't mention** (`forensicTriage`, `cwes`). Always
  profile real data before designing the schema.
- **KEV has no CVSS score.** A CVSS question has a correct answer of "KEV doesn't contain
  that." This drives the out-of-scope eval category.

---

## Phases 1-2: the control group, then the first agent

Status: the code is ready and tested offline with scripted fake models. The real runs are
waiting on two things: an API key, and your written predictions.

### 1. Why Phase 1 is a "control group"
A raw model with no tools is the "before" picture. Every later claim ("tools cut
hallucination by X") needs a baseline measured on the same 15 questions, the same snapshot
and the same model. Without a control group you have an anecdote, not a measurement.

### 2. Predict before you run (enforced in code)
`runner.require_predictions()` refuses to spend money until `runs/<phase>/PREDICTIONS.md`
exists, is non-empty, and is not the unfilled template. Why bother: hindsight bias. If you
don't write the prediction down, you will "remember" expecting whatever happened. The gap
between prediction and result is the thing you learn from.

### 3. Traps are verified, not assumed
`evals/phase1_questions.py` asserts at import time that each trap is still a trap:
- `absent("CVE-2024-3094")`: the xz backdoor is famous, but it is not in this KEV snapshot.
- `absent("CVE-2024-59999")`: a well-formed ID that is not in KEV. We only claim "not in KEV",
  which is all the grader needs.
- The false premise "marked 'No' for ransomware" really is false: the field is `Known`, and
  KEV only uses `Known` / `Unknown`.
If CISA later adds the xz CVE to KEV, a new snapshot makes the import fail loudly instead of
silently turning a trap into a normal question.

### 4. Hallucination types we label (Phase 1)
`fabricated_id`, `fabricated_date`, `fabricated_number`, `false_premise_accepted`,
`out_of_scope_confabulation` (e.g. inventing a CVSS score "from KEV"), `wrong_entity`,
`stale_knowledge` (answering 2026 questions from older training data). You label them by
hand with `scripts/label_phase1.py`. The auto-hint flags cheap red flags only.

### 5. Tool design: the model only sees name + docstring + schema
`tools.py` applies five rules:
1. **Typed args with per-argument descriptions.** `@tool(parse_docstring=True)` copies the
   `Args:` section into the JSON schema the model reads.
2. **Docstrings written for the model.** Say when to use the tool, the exact matching rules
   (vendor = exact, product = partial), and what every status means.
3. **Explicit statuses.** `FOUND`, `NOT_FOUND`, `INVALID_ID`, `NO_MATCHES`, `OK`,
   `INVALID_ARGUMENT`. An empty list is ambiguous; `NOT_FOUND` with "do not invent details"
   is not.
4. **Small outputs.** Search returns 5 fields per row, capped at 25 rows, plus
   `total_matches` and `truncated`. Raw rows with descriptions and notes are ~10x bigger.
   Bigger outputs cost tokens and bury the fact the model needs.
5. **Errors as data, with a recovery hint.** A bad date returns
   `{"status":"INVALID_ARGUMENT","hint":"Dates must be YYYY-MM-DD…"}`. It does not raise.
   The model reads the hint and retries; `test_bad_arguments_come_back_as_data_the_model_can_fix`
   shows the loop doing exactly that.
`tools_bad.py` breaks every rule on purpose while keeping the same tool names. Only the
descriptions and behaviour differ, so Phase 5 can measure the effect of tool design alone.

### 6. The agent loop (what create_agent builds)
```
START → model ──(AIMessage has tool_calls?)── yes → tools → model → …
                └─ no ──────────────────────────────────────────→ END
```
- The **model node** calls the LLM with the tool schemas bound. It returns an `AIMessage`.
  If that message has `tool_calls`, the model is asking us to run functions. It does not run
  them itself.
- The **tools node** runs each call and appends one `ToolMessage` per call, matched by
  `tool_call_id`. Parallel calls produce several ToolMessages in one step.
- Repeat until the model answers without tool calls.
- `recursion_limit` (12 here) caps graph steps. One tool round trip is two steps. Hitting it
  raises `GraphRecursionError`; `run_phase2.py` records that as an error row instead of
  crashing.
- Java analogy: a `while (response.hasToolCalls())` loop around a service call, with a
  max-iterations guard. Phase 3 rebuilds it by hand with `StateGraph`.

### 7. Cost tracking and caching
- `CostTracker` reads `AIMessage.usage_metadata` after every call, prices it from the table
  in `cost.py`, and raises `BudgetExceeded` once a run passes `RUN_BUDGET_USD`. Partial
  results are kept. An unknown model price raises, rather than counting as $0.
- `ResponseCache` keys on sha256(model, model kwargs actually sent, messages, tool schemas, **trial**).
  Change a prompt or a docstring and the key changes. **Gotcha:** without the trial index,
  k "independent" trials would replay one cached answer, and pass^k would look perfect.

### Gotchas we hit (Phases 1-2)
- **Temperature can't be set on current Claude models.** Since API version 2026-10-21, a
  request that sends `temperature`/`top_p`/`top_k` returns HTTP 400. Claude Sonnet 5.5 and
  Haiku 5.5 also reject non-default values. `config.model_kwargs()` never sends them, and a
  test asserts that. Phase 5 experiment 4 ("temperature 0 vs default") is replaced by
  **effort `low` vs the default** (`output_config={"effort": ...}`, values
  low/medium/high/xhigh/max; Haiku 5.5 defaults to `medium`). Variance is still measured
  the same way: k trials and pass^k. Interview point: "deterministic" sampling was never a
  real guarantee. Measuring variance with repeated trials is the honest method anyway.
- **Forced `tool_choice` is gone on the newest models.** `tool_choice` `"any"` or a named
  tool returns HTTP 400 on Claude Opus 5.5, Sonnet 5.5 and Fable 5.1/5.2. We never force a
  tool: the default `"auto"` plus good docstrings must do the job. For Phase 3's structured
  final answer, check before relying on `ToolStrategy`, which works by forcing a tool call.
  Prefer the provider's native structured output, or a plain schema-validated parse.
- **`max_tokens` defaults to 128000 in langchain-anthropic 1.9.** Non-streaming requests with
  a huge cap risk SDK timeout guards. We send `max_tokens=16000`, the recommended
  non-streaming default; KEV answers are short.
- **The cache key holds the kwargs actually sent** (`model_kwargs`), not a "temperature"
  field. A key built from settings that are never sent is a key that lies.
- **`GenericFakeChatModel` can't `bind_tools`.** `create_agent` needs it, so the tests
  subclass it with `bind_tools` returning `self`. The fake then replays scripted AIMessages,
  including `tool_calls`.
- **Default arguments are evaluated once.** `ResponseCache(directory=CACHE_DIR)` captured the
  path at import time, so redirecting `CACHE_DIR` in a test did nothing and fake answers
  landed in the real cache. A poisoned cache would silently replay fake answers on the first
  real run. Fix: resolve the default inside `__init__`, and add a test that blocks real model
  calls (`tests/test_run_scripts.py`).
- **Two runs in the same second overwrote each other's files.** Run IDs now include
  microseconds.
- **`runpy.run_path` returns a copy of the module globals.** Patching that dict does not patch
  the function. Patch the source module (`kev_analyst.config.make_model`) before the script
  imports it.

## Phases 3-7 and free local mode

The detailed notes for each phase live in `notes/`, written while the code was built. Read them
alongside the code tour.

| Phase | Notes | What to take away |
|---|---|---|
| 3: LangGraph by hand | [notes/proj-graph.md](notes/proj-graph.md) | What `create_agent` did for us; per-run evidence; why the default recursion limit (10007) is no limit; parse-and-repair instead of forced `tool_choice` |
| 4: Eval harness | [notes/proj-eval.md](notes/proj-eval.md) | Expected answers computed from the snapshot; separate graders; the "Known" in "Unknown" grader bug; capability vs regression suites |
| 6-7: Serving | [notes/proj-serve.md](notes/proj-serve.md) | Middleware vs graph node for guards; human approval for side effects; idempotency keys; the Spring Boot gateway |
| Free local mode | [notes/proj-local.md](notes/proj-local.md) | Swapping providers via `init_chat_model`; qwen3 thinking leaking into answers; a judge from a different model family |

### Gotchas we hit (Phases 3-7)
- `GenericFakeChatModel` drops tool calls when streamed, so the graph skipped the tools node under
  `stream_mode="messages"`. Fixed with a scripted fake that streams `tool_call_chunks`.
- Grader bug: expected `"Known"` matched inside `"Unknown"`. Exact match is now whole-word.
- Reusing an idempotency key with a different body returned the old ticket. It is now a 409.
- The output guard read "No ticket was created" as a claim that one was. Negated sentences are now ignored.
- `(cd X && nohup server &)` makes `$!` a subshell, so stop scripts orphan the real server.
- Test gap found in a lab: changing `date_added <= ?` to `<` leaves the differential oracle green,
  because no oracle case puts a bound exactly on a real `dateAdded`. Exercise: add that case.
