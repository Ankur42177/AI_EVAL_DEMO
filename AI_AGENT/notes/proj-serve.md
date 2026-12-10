# PROJ-SERVE notes: Phases 6-7 (agent service, human approval, gateway, ops)

For the parent to merge into LEARNING.md / CODE_TOUR.md.

## What was built
- `src/kev_analyst/api.py`: FastAPI routes. `POST /ask`, `GET /tickets/pending/{thread_id}`,
  `POST /tickets/pending/{thread_id}/decision`, `GET /tickets`, `GET /health`.
- `src/kev_analyst/service.py`: create_agent + middleware. It sets the limits (recursion 16,
  model calls 6, request tokens 60k), uses a checkpointer per process (InMemorySaver, or
  SQLite via `CHECKPOINT_DB`), and turns each request's run into a structured result.
- `src/kev_analyst/tickets.py`: the side-effecting `create_ticket` tool.
  - It validates input: INVALID_ID / NOT_IN_KEV.
  - Its idempotency key is the tool-call id (`InjectedToolCallId`).
  - Its store is the local JSON file, or the Spring service when `TICKET_SERVICE_URL` is set.
- `src/kev_analyst/fake_model.py`: `FakeKevModel`, a rule-based chat model behind
  `AGENT_MODEL=fake`, so the whole stack runs with no key.
- `gateway/`: Spring Boot 3.5.16, 19 tests. See `gateway/README.md`.
- Ops:
  - `gateway/stack.sh`, plus `--with-gateway` in `../start.sh` and the hook in `../stop.sh`.
  - The Dockerfiles, `docker-compose.yml`, `render.yaml` and `.github/workflows/ci.yml`.

## Guards: middleware vs graph node (the Phase 6 comparison)
Implemented as **middleware**:
- `input_guard` (`@before_model`, can jump to end): blocks empty or over-long questions
  before any model call.
- `token_budget` (`@before_model`): stops the loop past MAX_REQUEST_TOKENS.
- `output_check` (`@after_model`): replaces a final answer that claims "ticket was created"
  when this run has no CREATED/ALREADY_EXISTS create_ticket result. It keeps the same message
  id, so `add_messages` replaces the answer instead of appending.

| | Middleware (what we did) | Graph node |
|---|---|---|
| Where it lives | Attached to create_agent; runs around every model call | An explicit node + edges in your StateGraph |
| Good for | Cross-cutting checks that apply to every agent (auth-like input checks, budgets, PII redaction): like a servlet filter | Steps that are part of the *algorithm* and need their own routing (verify → loop back once → abstain) |
| Visibility | Shows as `input_guard.before_model` nodes in traces | First-class node in the graph diagram |
| Gotcha | Runs before EVERY model call, so the input guard must only look at a fresh HumanMessage | You own the wiring; easy to forget an edge |

The full grounding check (every CVE ID, date and number) is the Phase 3 verify node, a
**[ME]** exercise. `output_check` is deliberately narrow, so it doesn't do that exercise for
you. It catches hallucinated *actions*, the most dangerous kind for a side-effecting tool.

## Human approval (HumanInTheLoopMiddleware, verified against langchain 1.5.3)
- `interrupt_on={"create_ticket": {"allowed_decisions": ["approve","edit","reject"]}}`.
  The run pauses before the tool executes, and `invoke()` returns `__interrupt__`. The
  payload is `{action_requests:[{name,args,description}], review_configs:[...]}`.
- Resume with `Command(resume={"decisions":[{"type":"approve"}]})`. The other shapes are
  `{"type":"edit","edited_action":{"name","args"}}` and `{"type":"reject","message":...}`.
- A checkpointer + `thread_id` are mandatory: the pause is saved state.
- After an **edit**, the ToolMessage content is the middleware's notice followed by
  "Tool response:" and the real output. A parser must look after that marker. We hit this
  in the fake model.

## Bugs found while building (interview material)
1. **The idempotency key collided across threads.** The fake model reused tool-call ids, so
   an *edited* ticket for a different CVE came back as "ALREADY_EXISTS" for the old one. Two fixes:
   - unique ids;
   - a reused key with a **different payload** is now rejected (IdempotencyConflict / HTTP
     409), never silently replayed. This is the Stripe rule.
2. **The output guard flagged negations.** "No ticket was created" matched the claim regex,
   because the tool's own NOT_IN_KEV message said it. The fix is a per-sentence check with a
   negation word list. Remaining blind spots: paraphrases ("I've logged it for you"), other
   languages. That's why the deterministic check stays narrow and an LLM judge is the
   fallback for open-ended claims.
3. **`(cd X && nohup server &)` in a shell script:** the `&` backgrounds the whole list, so
   `$!` was a bash subshell. stop killed the wrapper and orphaned the real server, and the
   wrapper also held the caller's stdout pipe open, so the start command hung. Fix: `cd X;`
   first, then background only the server, with stdin from `/dev/null`.
4. **Gateway:** two constructors without `@Autowired`; header constraints switching Spring to
   `HandlerMethodValidationException`; and the internal service key exhausting its own rate limit.

## Deviation from the brief
The brief said to call `graph.build_graph` when importable. The service uses create_agent
(via `agent_v1.build_agent`) because the approval flow relies on `HumanInTheLoopMiddleware`,
which only plugs into create_agent. Switching to the hand-built Phase 3 graph needs that graph
to support the same tools, a checkpointer and an `interrupt()` before create_ticket.

## Not verified
- **Docker images:** the Docker daemon was not running, so neither image has been built.
- **render.yaml:** not deployed. Its `fromService` / `RENDER_EXTERNAL_URL` wiring follows
  Render's Blueprint format; check it against the current docs.
- **CI:** the GitHub Actions workflow has not run yet. It runs on the first push or PR.
