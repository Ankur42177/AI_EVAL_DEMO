# Versions and docs check (2026-12-10)

Installed with `uv add` into a Python 3.12 venv and printed with `importlib.metadata`.
`uv.lock` pins the full tree.

| Package | Version |
|---|---|
| python | 3.12.16 |
| langchain | 1.5.3 |
| langchain-core | 1.9.2 |
| langgraph | 1.3.0 |
| langgraph-checkpoint | 4.3.2 |
| langgraph-checkpoint-sqlite | 3.1.3 |
| langchain-anthropic | 1.9.0 |
| anthropic | 2.19.0 |
| agentevals | 0.0.9 |
| openevals | 0.2.6 |
| langsmith | 0.16.10 |
| fastapi | 0.166.0 |
| uvicorn | 0.56.0 |
| pydantic | 2.14.4 |
| pytest | 9.2.0 |
| uv | 0.13.13 |

## How the APIs were verified

1. **Introspection of the installed packages** (`inspect.signature`, `dir()`). This is the
   source of truth for *this* lockfile.
2. **The official docs** at docs.langchain.com, read on 2026-12-10:
   - Agents: https://docs.langchain.com/oss/python/langchain/agents
   - Middleware: https://docs.langchain.com/oss/python/langchain/middleware
     (and `/middleware/custom`, `/human-in-the-loop`)
   - Models: https://docs.langchain.com/oss/python/langchain/models
   - Migration to v1: https://docs.langchain.com/oss/python/migrate/langchain-v1
   - Persistence: https://docs.langchain.com/oss/python/langgraph/persistence
   - Interrupts: https://docs.langchain.com/oss/python/langgraph/interrupts
   - Streaming: https://docs.langchain.com/oss/python/langgraph/streaming

## Docs vs memory: what changed

| Area | Old (pre-1.0 memory) | Current (docs + introspection) | Source |
|---|---|---|---|
| Building an agent | `langgraph.prebuilt.create_react_agent` | `from langchain.agents import create_agent` | migrate/langchain-v1 |
| System prompt | `prompt=` | `system_prompt=` (string preferred) | migrate/langchain-v1 |
| Hooks | `pre_model_hook` / `post_model_hook` | middleware: `before_model`, `after_model`, `wrap_model_call`, `wrap_tool_call`, `before_agent`, `after_agent` (decorator or `AgentMiddleware` subclass) | middleware, middleware/custom |
| Early exit | custom edge logic | a hook returns `{"jump_to": "end"}`, declared with `can_jump_to=["end"]` | middleware/custom |
| Custom state | Pydantic / dataclass / TypedDict | `state_schema` must be a **TypedDict** | migrate/langchain-v1 |
| Tools arg | could pass a `ToolNode` | list of tools/callables; `ToolNode` and pre-bound models are not accepted | migrate/langchain-v1 |
| Tool errors | `ToolNode(handle_tool_errors=...)` | `@wrap_tool_call` middleware | migrate/langchain-v1 |
| Runtime data | `config["configurable"]` | `context=` + `context_schema=` (old style still works) | migrate/langchain-v1 |
| Streaming node name | `"agent"` | `"model"` | migrate/langchain-v1 |
| Structured output | `response_format=("prompt", Schema)` allowed | prompted form removed; `response_format=Schema` or `ToolStrategy` / `ProviderStrategy` from `langchain.agents.structured_output`; result in `result["structured_response"]` | agents, migrate/langchain-v1 |
| Legacy agent loop | `AgentExecutor`, `initialize_agent` | **not importable** from `langchain.agents` (verified: `ImportError`); legacy chains live in `langchain-classic` | introspection, migrate/langchain-v1 |
| `create_react_agent` | the standard way | **still importable** from `langgraph.prebuilt` with no import-time warning, but superseded; we do not use it | introspection |
| HITL | hand-rolled interrupts | `HumanInTheLoopMiddleware(interrupt_on={"tool": True \| {"allowed_decisions": [...]}})`; decisions `approve`, `edit`, `reject`, `respond`; resume with `Command(resume={"decisions": [{"type": "approve"}]})` | human-in-the-loop |
| Interrupt payload | `result["__interrupt__"]` | with `version="v2"`: `result.interrupts`; several interrupts resume as `Command(resume={i.id: value ...})`; matching is by index within a node | interrupts |
| Interrupt schema | n/a | `interrupt(value, response_schema=...)` needs `langgraph>=1.2.12` (we have 1.3.0) | interrupts, introspection |
| Stream output | shape varies with options | `version="v2"`: every chunk is `{"type", "ns", "data"}`; modes `values`, `updates`, `messages`, `custom`, `checkpoints`, `tasks`, `debug` | streaming |
| Model init | provider-specific classes | `init_chat_model("anthropic:claude-haiku-5-5")` or `model_provider=`; no v1 change to provider handling | models |

### Things the docs left unclear (check before relying on them)
- `get_state` / `get_state_history` were not covered on the pages read; verify by
  introspection in Phase 3.
- The agents/HITL pages show `stream_events(..., version="v3")`, but the streaming page
  documents only v1/v2. We will check the installed signature before use.

### Middleware available in this langchain version (introspected)
`HumanInTheLoopMiddleware`, `ModelCallLimitMiddleware`, `ToolCallLimitMiddleware`,
`ModelRetryMiddleware`, `ToolRetryMiddleware`, `ModelFallbackMiddleware`,
`SummarizationMiddleware`, `PIIMiddleware`, `LLMToolSelectorMiddleware`,
`ContextEditingMiddleware`, `ToolErrorMiddleware`, `ModelRefusalMiddleware`,
`TodoListMiddleware`, `LLMToolEmulator` and others. Phases 2, 5 and 6 use the call-limit,
HITL and custom middleware.
