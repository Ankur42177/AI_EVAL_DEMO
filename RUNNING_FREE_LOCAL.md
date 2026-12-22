# Free local mode: run the agent with no API key

**In one sentence:** Ollama runs an open-weight language model on your own Mac, and one env
var (`AGENT_MODEL=ollama:qwen3:1.7b`) points the whole project at it: free, private, offline.

**Why should I care?** You can do every hands-on step (predict, run, label, grade, compare)
today without paying or signing up for anything. The method you learn is the same one you
would use with Claude. Only the model behind it changes.

---

## Laptop profile (the default since 2026-12-22)

The goal: the model must not slow the Mac down (at most 2-3 GB of memory) and must answer in
2-3 seconds. Measured on this 16 GB Mac with warm models, through the real tool-calling agent:

| Model | Role | Memory loaded (`ollama ps`) | Time per full answer |
|---|---|---|---|
| `qwen3:1.7b`, thinking off, 4K context | **Agent (default)** | 1.5 GB | 1.0-2.6 s typical (avg 2.2 s over 8 questions; a long list answer 6.3 s) |
| `llama3.2:3b` | **Judge (default)**, a different family | 2.6 GB | 1.45 s per verdict |
| `qwen3:4b-instruct` | Larger agent, opt-in (`--allow-large`) | 3.2 GB | 2.3-2.9 s |
| `qwen3:8b`, thinking on | Retired default | 5.6 GB | 30-60 s |

Why it is fast: **thinking off** (`OLLAMA_REASONING=off`, the biggest lever), short replies
(`OLLAMA_NUM_PREDICT=256`), a 4K context (`OLLAMA_NUM_CTX=4096`) and `OLLAMA_KEEP_ALIVE=10m` so the
model is not reloaded between questions. Load one model at a time; set
`OLLAMA_MAX_LOADED_MODELS=1` before `ollama serve` to enforce it.

**The trade-off: small is fast, not accurate.** With tools, qwen3:1.7b still wrote 2023-05-01 for
CVE-2021-44228 although the tool returned 2021-12-10, read `returned: 10` as a total, and turned
`catalog_version: 2026.12.09` into an invented date. That is what the graders and the verify node
are for. The sections below describe the earlier 8B setup and its measurements, kept for reference.

## Quick start

```bash
cd ~/Desktop/AI_AGENT_EVAL
./start.sh --with-ollama          # starts Ollama (if not running) + the explorer
ollama list                       # see which models are on this Mac

cd AI_AGENT
cp .env.example .env              # then, in .env, swap to the "free local mode" lines:
#   AGENT_MODEL=ollama:qwen3:1.7b
#   JUDGE_MODEL=ollama:llama3.2:3b

uv run pytest -m local -v         # one live check: a local model calls the real get_cve tool
uv run python scripts/run_phase1.py --dry-run --limit 3   # preview, costs nothing
```

Then follow the normal Phase 1 steps: write `runs/phase1/PREDICTIONS.md` first (the runner
refuses to start without it), run, and label. Every run costs **$0**.

To stop: `./stop.sh`. It stops Ollama **only if** `start.sh --with-ollama` started it. An
Ollama you started yourself (the menu-bar app, `brew services`, another terminal) is left alone.

You can also override the model for one run without editing `.env`:

```bash
uv run python scripts/run_phase2.py --model ollama:qwen3:1.7b --limit 3
```

---

## What Ollama is, in plain words

- **A model runner.** It downloads open-weight models (the files are the model's learned
  numbers) and runs them on your CPU/GPU. On Apple silicon it uses the Mac's unified memory.
- **A local server.** `ollama serve` listens on `http://127.0.0.1:11434`. LangChain's
  `ChatOllama` talks to it the way `ChatAnthropic` talks to Anthropic's API.
- **Nothing leaves the Mac.** Questions and tool outputs stay local: no key, no bill, and it
  works offline once the models are downloaded.

| Command | What it does |
|---|---|
| `ollama serve` | Start the server (or `./start.sh --with-ollama`) |
| `ollama list` | Models downloaded on this Mac |
| `ollama pull qwen3:8b` | Download a model (one time) |
| `ollama ps` | Models currently loaded in memory |
| `ollama rm <model>` | Delete a model to free disk |

---

## Models pulled for this project, and why

| Model | Size on disk | Role | Why this one |
|---|---|---|---|
| `qwen3:8b` | 5.2 GB | **Default agent** (`AGENT_MODEL`) | Well-known open model with tool calling; fits 16 GB RAM |
| `qwen3:1.7b` | 1.4 GB | Phase 5 "smaller vs larger model" | Same family as the agent, so only *size* changes |
| `llama3.1:8b` | 4.9 GB | **Judge** (`JUDGE_MODEL`) | A *different family* from the agent (see caveats) |
| `qwen3:4b`, `qwen3:4b-instruct` | 2.5 GB each | Already on this Mac | Handy for quick, faster experiments |

Download times on this Mac: `qwen3:8b` 473 s (~8 min), `qwen3:1.7b` 120 s. `llama3.1:8b` stalled at ~100% for 4.5 h and failed (exit code 1); a second `ollama pull` resumed from the partial file and finished in under 3 minutes. **If a pull hangs, stop it (Ctrl+C) and run the same command again: Ollama resumes, it does not restart.**

---

## How fast is it? (measured on this Mac: 16 GB RAM, Apple silicon)

One agent round trip = question → model asks for `get_cve` → tool runs → model answers
(two model calls). Prompt: *"Call get_cve for CVE-2021-44228 and tell me the vendor, product
and date added."*

| Model | Cold (first call loads the model) | Warm | Tokens (in / out, final call) |
|---|---|---|---|
| `qwen3:4b` | 42.0 s | 25.6 s | 1,590 / 260 |
| `qwen3:8b` | 37.8 s | 29.6 s | 1,316 / 267 |
| `llama3.1:8b` as judge (one PASS/FAIL call) | n/a | 4.2 s | short |

Measured with nothing else heavy running. During a parallel model download the same warm run
took 102.7 s, so close other heavy work before timing anything.

What this means:

- A 15-question Phase 1 run (no tools, one call each) takes a few minutes. A Phase 2 run (tools,
  2-4 calls each) takes several minutes. Use `--limit 3` while you iterate.
- **The response cache makes re-runs instant.** Grading or re-reporting an old run never
  calls the model again.
- Memory: an 8B model uses roughly 5-6 GB while loaded. Ollama unloads idle models after a
  few minutes (`ollama ps` shows what is loaded). Close heavy apps if things slow down.

---

## Gotchas we hit (and fixed)

1. **Thinking leaks into the answer.** qwen3 models "think" before answering. With
   `reasoning=False`, qwen3:4b *still* thought, and the thinking ("Okay, the user is asking...")
   ended up at the start of the answer, so graders would treat it as claims. With
   `reasoning=True` the answer is clean and the thinking is stored separately
   (`additional_kwargs["reasoning_content"]`), at the same speed (14.5 s vs 14.8 s).
   The project's default `OLLAMA_REASONING=auto` turns it on for any model Ollama says can think.
2. **The model embellishes beyond the evidence.** In the qwen3:8b smoke test the facts were
   right, but one run added *"was added to KEV due to its exploitation in ransomware
   campaigns"*. The tool output only says ransomware use is `Known`; the causal "due to" is
   invented. This is exactly the kind of unsupported claim the Phase 3 verify node and the
   Phase 4 groundedness grader exist to catch.
3. **Duplicate tool calls.** On one cold run qwen3:4b asked for the same `get_cve` twice in a
   single step. That is harmless for read-only tools and dangerous for side effects, which is
   why Phase 6 adds human approval and idempotency keys before `create_ticket` can write.
4. **Settings differ per provider.** Ollama calls max tokens `num_predict` and accepts
   `temperature`. Claude uses `max_tokens`, accepts `effort` and rejects `temperature`.
   `config.model_kwargs()` sends the right ones and refuses the wrong ones, so you get an error
   instead of a silently ignored setting.

---

## Caveats: read before you quote a number

- **Results describe the local model, not Claude.** A small local model hallucinates
  differently (usually more). Free mode teaches the *method*. Write the model name in every
  EXPERIMENTS.md entry and never mix local and Claude numbers in one comparison.
- **The judge should be a different model.** Models tend to rate answers in their own style
  higher (self-preference bias). That's why the free-mode judge is `llama3.1:8b` (Llama)
  while the agent is `qwen3` (Qwen). A different family is nice to have, not required: if you
  don't want the extra 4.9 GB, `JUDGE_MODEL=ollama:qwen3:8b` works too. Then write
  "same-family judge" next to every judge number, because it is likely to be lenient. Either
  way a small judge is a weak judge, so the Phase 4 calibration against your own hand labels
  matters even more here. In a quick check, llama3.1:8b correctly FAILed an answer whose date
  (2021-12-11) didn't match the tool output (2021-12-10).
- **Temperature works locally.** The Phase 5 temperature experiment, impossible on Claude
  5.5 (HTTP 400), runs locally: `--temperature 0` vs default. `--effort` is Claude-only and is
  refused for local models.
- **Laptop limits.** Speed depends on what else is running. Plug in the charger for long runs.

---

## Java / Spring analogy

| Free local mode | Spring equivalent |
|---|---|
| `AGENT_MODEL=ollama:qwen3:8b` vs `anthropic:...` | A Spring profile (`local` vs `prod`) swapping a bean implementation |
| `init_chat_model(...)` picking `ChatOllama` / `ChatAnthropic` | A factory bean returning one implementation of the same interface |
| `ollama serve` on :11434 | Running a dependency locally (e.g. Testcontainers Postgres) instead of the managed one |
| `pytest -m local` (skips when Ollama is down) | A JUnit `@EnabledIf` / `@Tag("integration")` test |
