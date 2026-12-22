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
- Test gap found in a lab: changing `date_added <= ?` to `<` left the differential oracle green,
  because no oracle case put a bound exactly on a real `dateAdded`. Fixed: `tests/test_oracle.py`
  now has boundary cases (start = end = 2021-12-10, Log4Shell's day) and a test that the result
  is not empty. Both `<=` -> `<` and `>=` -> `>` now fail the suite.

## Phases 5-7: experiments, injection, online eval, and what real runs taught us

Detailed notes: [notes/proj-complete.md](notes/proj-complete.md) and [notes/proj-finish.md](notes/proj-finish.md).

### 1. Experiments are configuration, not code
`scripts/run_experiment.py` runs the seven Phase 5 experiments; each variant is just a list of
`run_evals.py` flags, and every flag goes into the cache key so a treatment can never be served
the baseline's cached answer. Each experiment has its own predictions gate.
`summarize_experiment.py` builds the before/after table and a trade-off SVG from real runs only.

### 2. Prompt injection: probabilistic vs deterministic defences
The fixture (`injection.py`) poisons one record's description on its way out of the tool; the
snapshot is never touched. Wrapping tool output as data plus a system-prompt rule only lowers
the odds. Code checks hold even when the model falls for it: a CVE counts only if a tool
returned it as a `cve_id` field (structure is a trust boundary, free text is not), and
`create_ticket` runs only if the user's own message asked for it. Redact the offending
sentence rather than blocking the answer, or hallucination just moves into over-refusal.

### 3. Online eval grades only what needs no ground truth
Live questions have no expected answer, so a sample (`ONLINE_EVAL_RATE`, default 10%) is
checked after the response is sent for reference-free properties: cited CVEs came from tools,
and no new facts appear after a NOT_FOUND. `trace_to_task.py` turns a flagged trace into an
eval task whose expected value is code over the snapshot, never the model's answer.

### 4. Root cause of a real hallucination: the wrong tool, then the wrong entry
On qwen3:1.7b, "When was CVE-2021-44228 added to KEV?" was right only 2 of 5 times. Every wrong
run called `search_kev(keyword="CVE-2021-44228")`; the only keyword match was CVE-2021-45046
(added 2023-05-01, its description mentions 44228), and the model credited that date to 44228.
- First fix tried: return a hint ("call get_cve instead"). Result: 0 of 5. The small model
  ignored the hint and invented a date, and adding "never pass a CVE ID" to the docstrings
  pulled it toward `search_kev` every time.
- Fix kept: a CVE ID in any text filter of `search_kev` / `count_kev` returns the exact
  `get_cve` result (`EXACT_CVE_LOOKUP`). Result: 10 of 10 correct, 1.4-2.1 s each.
- Lessons: deterministic code beats asking a small model to obey; mentioning a thing in a
  docstring can attract the behaviour you meant to forbid; and a naive "does this date appear
  in a tool output?" verify check would have PASSED the wrong answer, because 2023-05-01 really
  was in the output. The verify node as implemented checks presence only (its contract), so
  it would pass this too: the exact-lookup tool fix and the LLM judge are what cover it.

### 5. A grader false negative, found by real transcripts
The agent's correct abstention "The CVSS base score for CVE-2023-4863 is not provided in the
CISA KEV catalog" was graded as an answer: no abstention pattern matched "not provided in".
The patterns now cover "not provided / stored / recorded ... in" and "does not have / hold /
cover ...", with tests in both directions so real answers that contain a new date or number
still count as answers. Triage label: grader bug, not agent bug.

### 6. A CI gate must be able to fail
`run_evals.py` exited 0 even when trials failed, so CI could never catch a regression.
`--min-pass-rate` and `--min-category-pass` now exit 1 and print the failing categories. CI
runs the 22 regression tasks with the deterministic fake agent (68.2% overall, lowest category
50%) against bars of 0.65 and 0.5, so a break in the harness, graders or tasks fails the build.

### Gotchas we hit (Phases 5-7)
- `--out-dir` outside the project crashed the final print (`Path.relative_to`); fixed.
- Docker Desktop is installed but its daemon was off, so the images were not built here;
  `docker compose config` validates the compose file without the daemon.

## The three [ME] exercises, implemented

These were left for you to write. They are now written (by an agent, on request), and their
tests run in every `uv run pytest`, CI included. Read the code next to this section; the
solution is short on purpose.

### 1. The verify node (`src/kev_analyst/verify.py`)
**In plain words:** before the agent's answer leaves the graph, a few lines of code pick out
every CVE ID, date and number in it and check that this run's tool outputs actually contain
it. If something is missing, the agent gets one chance to fix it. If it fails again, the user
gets an honest "I can't verify that" instead of a confident guess.

<details><summary>How it works, and the trade-offs</summary>

- `find_ungrounded(final, evidence, question)` lists the claims with `claims.find_claims`
  (in order of appearance), adds the cited CVE IDs, and keeps the ones not found in
  `extract_facts(evidence)`. The rules differ by kind, and each difference is a decision:
  - **CVE IDs must come from a tool, never from the question.** The user may have typed a
    fake ID; repeating it back as fact is how "CVE-2099-0001 was added on ..." starts.
  - **Dates must come from a tool.**
  - **Numbers may also come from the question.** Echoing "in 2024" is not a new claim.
- `verify_node` turns that list into the graph contract: grounded -> keep `final`; first
  failure -> `final=None` plus a `HumanMessage(name="verifier")` naming every bad value;
  second failure -> the fixed abstention text.
- **Hole found in a real run, then closed:** the first version checked ISO dates only.
  With tools removed, qwen3:1.7b answered "added ... on April 14, 2023" (wrong; it is
  2021-12-10) and verify flagged only the CVE ID, not the date. Fix: one argument, verify now
  calls `find_claims(final.answer)` so written-out dates are normalised to ISO and checked too
  (test: `test_written_out_dates_are_checked_too`). Lesson: run the check against real model
  output, not only the examples you thought of.
- **Presence, not attribution:** a real date from the tool output attached to the wrong CVE
  passes (see section 4 above). Tying each date to its CVE needs parsing the JSON per entry;
  the LLM judge covers it instead.
</details>

### 2. The groundedness grader (`graders.grade_groundedness`)
**In plain words:** the same check as the verify node, but run AFTER the fact by the eval
harness, to measure how often answers contain facts the run never looked up.

<details><summary>How it works, and the trade-offs</summary>

- It shares the extraction with verify (`claims.find_claims` + `claims.unsupported`), so the
  in-graph check and the eval measure the same thing and cannot drift apart.
- Two deliberate differences from verify: natural-language dates are normalised and checked
  ("April 12, 2024" == 2024-04-12), and a CVE ID the user typed counts as supported. The grader
  measures fabrication; whether the agent looked the ID up is the trajectory grader's job.
  Verify is stricter because it can still send the agent back.
- The four design answers (also in the code):
  1. Derived numbers ("539 days later") are flagged: an accepted false positive. A strict grader
     you sometimes overrule beats a lenient one that silently misses.
  2. Normalise on both sides, once, in `claims.py`: compare ISO to ISO, never parse JSON here.
  3. "1 of the 36" counts as a claim; list numbering ("1. " at a line start) does not.
  4. Per run, not against the whole database: every real date is somewhere in 1,819 entries,
     so a whole-database check would pass facts the agent never looked up.
- Effect on reports: hallucination rates are no longer a lower bound; the groundedness column
  shows real pass counts instead of `n/a ([ME])`.
</details>

### 3. pass@k and pass^k (`src/kev_analyst/metrics.py`)
**In plain words:** run each task n times. pass@k asks "if I get k tries, will at least one
work?". pass^k asks "if I run it k times, will ALL of them work?". The first is for "generate
options, a human picks"; the second is for "an analyst trusts every answer".

<details><summary>How it works, and the trade-offs</summary>

- pass@k = 1 - C(n-c, k) / C(n, k) and pass^k = C(c, k) / C(n, k), with `math.comb`. Both
  imagine drawing k of your n runs without replacement.
- No special cases: `comb` returns 0 when you ask for more items than exist, so "n-c < k"
  gives pass@k = 1.0 and "c < k" gives pass^k = 0.0 on their own.
- Why not 1 - (1 - c/n)^k: plugging the sample rate into the formula is biased. For n=10,
  c=3, k=3 the plug-in says 0.657; the unbiased estimate is 0.708.
- Bad arguments (n < 1, c outside [0, n], k outside [1, n]) raise `ValueError` rather than
  returning a number that looks valid.
</details>
