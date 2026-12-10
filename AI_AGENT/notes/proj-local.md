# PROJ-LOCAL notes: free local mode (Ollama)

For the parent to merge into LEARNING.md and CODE_TOUR.md.

## LEARNING.md: concepts and gotchas

- **The provider is config, not code.** `init_chat_model("ollama:qwen3:8b")` returns a
  `ChatOllama`; `"anthropic:claude-haiku-5-5"` returns a `ChatAnthropic`. Every runner, the
  agent and the cache take the same `provider:model` string, so the switch is one env var
  (`AGENT_MODEL`). That is the payoff of never importing a provider class directly.
- **Only the first colon is the provider.** Ollama tags contain colons too (`qwen3:8b`).
  `init_chat_model` splits on the first one; `config.provider_of` does the same. A bare
  `qwen3:8b` is refused as ambiguous instead of guessed.
- **Each provider accepts different settings.**
  - Claude: `max_tokens`, `output_config.effort`. Temperature is rejected (HTTP 400).
  - Ollama: `num_predict` (its name for max tokens), `temperature`, `reasoning`. `effort` does
    not exist there.
  - `config.model_kwargs(model=...)` builds the right dict per provider and refuses a setting
    the provider would reject or silently ignore. The cache key uses that dict, so a local
    run and a Claude run can never share an entry.
- **Gotcha, measured: thinking models leak scratch work into the answer.** On qwen3:4b
  (Ollama 0.40.17), `reasoning=False` did NOT stop the thinking. The model still produced
  ~525 output tokens and the thinking arrived, untagged, at the start of the answer ("Okay,
  the user is asking..."). With the library default (`None`) it arrives inside `<think>`
  tags. Either way a groundedness grader would score scratch work ("let me recall what I
  know about CISA...") as claims. `reasoning=True` gave the same speed (14.5 s vs 14.8 s)
  and a clean answer, with the thinking moved to `additional_kwargs["reasoning_content"]`.
  So the default `OLLAMA_REASONING=auto` sends `reasoning=True` whenever Ollama's
  `/api/show` lists the `thinking` capability.
  - **Interview angle:** "what counts as the answer?" is a grader-design decision. Strip or
    separate reasoning *before* grading, and log it separately for debugging.
- **Gotcha, observed: duplicate parallel tool calls.** On a cold run qwen3:4b emitted the
  same `get_cve(CVE-2021-44228)` call twice in one AIMessage. It is harmless for read-only
  tools but would double-fire a side-effecting tool. That is one more reason Phase 6 puts
  `create_ticket` behind human approval plus an idempotency key.
- **$0 is not free.** Local tokens cost nothing per token, but each warm agent round trip
  takes seconds (see the timings in RUNNING_FREE_LOCAL.md). `CostTracker` still counts tokens,
  so local and Claude runs report comparable token numbers. A $0 budget never trips locally.
- **Results don't transfer.** A local 4-8B model hallucinates differently (and usually more)
  than Claude. A local run teaches the *method* (predict, run, label, grade, compare). Its
  numbers describe that model only, so label every EXPERIMENTS.md entry with the model.
- **Judge independence.** The free-mode judge is `llama3.1:8b`, a different family from the
  `qwen3` agent, to reduce self-preference bias. It's still a small judge, so Phase 4
  calibration against your hand labels matters even more.

## CODE_TOUR.md: stops

- `src/kev_analyst/config.py`
  - `provider_of` / `is_local`: provider parsing.
  - `model_kwargs`: per-provider settings, with refusals.
  - `ollama_reasoning` + `ollama_capabilities`: the thinking-leak fix.
  - `require_credentials`: a local model needs a running server, not an API key.
  - Try: `uv run pytest tests/test_local_models.py -v`
- `src/kev_analyst/cost.py`, `price_usd`: local providers return $0, tokens still counted.
- `src/kev_analyst/runner.py`: the `--temperature` flag (local models only).
- `tests/test_local_models.py::test_live_local_tool_call` (marker `local`): a real local model
  calls the real `get_cve` tool. Try: `uv run pytest -m local -v` (needs Ollama + qwen3:8b).
- `../start.sh --with-ollama` / `../stop.sh`: start Ollama, and stop it only if we started it
  (marker `.run/ollama.started`).
