# Phase 3 notes (PROJ-GRAPH): the agent rebuilt by hand in LangGraph

Files: `src/kev_analyst/state.py`, `graph.py`, `checkpointing.py`, `fakes.py`, `verify.py` (implemented; was [ME]),
`scripts/demo_phase3.py`, `tests/test_graph.py` (18), `tests/test_verify_me.py` (21, `-m me`).

Run it: `uv run python scripts/demo_phase3.py` (offline, no key; the tools are real).

## What create_agent was doing for us

| create_agent (Phase 2) | Hand-built graph (Phase 3) |
|---|---|
| binds tool schemas to the model | `model.bind_tools(tools)` once in `build_graph` |
| prepends `system_prompt` each call | `agent` node: `[SystemMessage(prompt), *messages]` |
| "model" node | `agent` node |
| "tools" node (ToolNode) | `tools` node, hand-written (`run_tools`) |
| loops while the AIMessage has tool_calls | `route_after_agent` conditional edge |
| `response_format` -> `structured_response` | `finalize` node: parse JSON + Pydantic + 1 repair |
| nothing per-run | `start_run` node resets per-run fields |

## Node-by-node map

```
START -> start_run -> agent --tool_calls--> tools -> agent ...
                        \--none--> finalize --parsed--> [verify] -> END
                                      \--unparseable (1st)--> agent   (format_repair message)
                                   verify --1st failure (final=None)--> agent   (verifier message)
```

- **start_run**: returns `{"tool_evidence": RESET, "verify_attempts": 0, "repair_attempts": 0, "final": None}`.
  The conversation (`messages`) is kept; per-run fields are cleared. Without this, a second
  question on the same thread inherits the first run's tool outputs, and verify would accept
  a fact that this run never looked up.
- **agent**: one model call. Returns `{"messages": [AIMessage]}`; `add_messages` appends it.
- **tools**: runs each tool call, appends one ToolMessage per call (matched by `tool_call_id`),
  and records `{"tool", "args", "tool_call_id", "output"}` in `tool_evidence`.
  Differences from `ToolNode`: sequential (ToolNode can run calls in parallel), evidence
  capture, and our own handling of unknown tools and exceptions. We don't need ToolNode's
  injected state/store args or tools that return `Command`.
- **finalize**: parse the last AIMessage into `FinalAnswer`. On failure, send one
  `HumanMessage(name="format_repair")` with the exact error. On a second failure, mark it
  `insufficient_evidence=True`: free text is never passed off as a checked answer.
- **verify** ([ME]): the contract is `final=None` means "loop back", anything else ends the run.

## Decisions and why

- **Structured output via parse-and-validate, not ToolStrategy / forced tool_choice.**
  Claude Opus/Sonnet 5.5 reject forced `tool_choice` (HTTP 400). Provider-native structured
  output is provider-specific, and we also run on Ollama and fake models. A JSON reply +
  Pydantic + one repair is portable, testable offline, and fails visibly.
- **Explicit `recursion_limit=25`.** The langgraph 1.3.0 default is 10007, effectively no cap.
  `ask()` catches `GraphRecursionError` and returns an abstention. It also closes any dangling
  tool_calls in the saved thread with "Cancelled" ToolMessages; otherwise the next turn's
  history has tool_calls with no results, which chat APIs reject.
- **`final` stored as a dict**, not a Pydantic object: every checkpointer serializes it.

## Gotchas we hit

1. **`GenericFakeChatModel` drops `tool_calls` when streamed.** Under
   `stream_mode="messages"` LangChain calls the model's stream path, and that fake only
   streams text. The graph then silently routes to "no tool call". `fakes.ScriptedChatModel`
   streams `tool_call_chunks` like a real provider. Lesson: a fake that differs from
   production in one code path can hide bugs in exactly that path.
2. **History has 7 snapshots for one tool round trip**, not 6: there's an input checkpoint
   (step -1, next=`__start__`) and a final one (next=`()`). Each snapshot is saved BEFORE
   the node named in `.next` runs.
3. **SqliteSaver connections**: create with `check_same_thread=False`; the caller closes `saver.conn`.

## Checkpointers: why Postgres in production

| | InMemorySaver | SqliteSaver | Postgres |
|---|---|---|---|
| Survives restart | no | yes | yes |
| Shared by many app replicas | no | no (one file, one host) | yes |
| Concurrent writers | n/a | one at a time | yes |
| Backups / HA / retention jobs | no | manual | standard |
| Use for | tests, demos | local dev, single process | production |

On Render's free tier the disk is ephemeral too, so even SQLite checkpoints vanish on redeploy.

## Stream modes: when to use which

| Mode | What you get | Use it for |
|---|---|---|
| `updates` | per node, only the keys it changed | progress UI ("searching KEV..."), logs |
| `values` | the whole state after every super-step | debugging, snapshot tests |
| `messages` | LLM tokens (+ whole messages from non-LLM nodes) | typing-style chat UI |
| `custom` | whatever a node emits with `get_stream_writer()` | domain progress events |
| `debug` | everything, very verbose | deep debugging only |

With `version="v2"` every chunk is `{"type", "ns", "data"}`, so mixed modes are easy to tell apart.

## Grounding: code check vs LLM check

- **Code (the verify node)**: CVE IDs, ISO dates and counts are exact tokens. Either they occur
  in this run's tool outputs or they don't. That's deterministic, free and fast, and it can't
  be argued with or prompt-injected.
- **LLM judge, still needed for**: paraphrased claims ("Ivanti is used by ransomware gangs"
  when the tool said `Unknown`), wrong entity attribution (a real date attached to the wrong
  CVE), and whether the answer actually addresses the question. Phase 4 grader (e) covers these.
- The code check has known limits, encoded in the [ME] tests: it ignores dates not written as
  YYYY-MM-DD, and it allows numbers echoed from the question. Write such trade-offs down.

## Code tour stops (for CODE_TOUR.md)

- `src/kev_analyst/state.py`: `AgentState` and `evidence_reducer` (the RESET sentinel).
- `src/kev_analyst/graph.py`: `build_graph` (nodes + edges), `finalize`/`parse_final`,
  `ask` (recursion limit to abstention), `_close_dangling_tool_calls`.
- `src/kev_analyst/checkpointing.py`: the InMemorySaver vs SqliteSaver helpers.
- `src/kev_analyst/fakes.py`: a scripted model that streams tool calls correctly.
- `src/kev_analyst/verify.py`: `find_ungrounded` and `verify_node` (implemented; was [ME]). Try it with
  `uv run pytest -m me tests/test_verify_me.py -v`.
- `scripts/demo_phase3.py`: sections (a)–(f).
