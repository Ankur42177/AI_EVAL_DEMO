# kev-gateway (Java · Spring Boot 3.5)

**In one sentence:** the public front door of KEV Analyst. It checks API keys, rate-limits
each key, enforces a daily model-spend cap, forwards questions to the Python agent service,
and hosts the ticket system the agent's `create_ticket` tool writes to.

**Why a separate Java service?** The Python side is where the AI ecosystem lives (LangChain,
LangGraph, evals). The concerns here (auth, quotas, money, idempotent writes) are classic
platform work that JVM teams already run well. Splitting them also means the agent service
never faces the internet directly.

```
client ─► RequestIdFilter ─► ApiKeyFilter ─► AskController ─► AgentClient ─► Python /ask
          (trace id + MDC)   (401 / 429)     (402 spend cap)  (timeouts, 1 retry)
                                             TicketController ─► TicketStore (JSON file, idempotent)
```

## Run it

```bash
mvn -q test                          # 19 tests: unit + full-app MockMvc
../start.sh --with-gateway           # agent service (:8000, fake model) + gateway (:8080)
curl -s -X POST localhost:8080/api/ask -H 'X-API-Key: dev-key-change-me' \
     -H 'Content-Type: application/json' -d '{"question":"How many Microsoft entries in 2024?"}'
../stop.sh
```

Endpoints: `POST /api/ask`, `GET /api/tickets/pending/{threadId}`,
`POST /api/tickets/pending/{threadId}/decision`, `GET /api/spend`, `POST|GET /tickets`
(all need `X-API-Key`), `GET /actuator/health` (open).

## Class by class: concept, and the Python counterpart

| Class | Concept you learn | Python counterpart in `AI_AGENT/` |
|---|---|---|
| `config/GatewayProperties` | Typed config: a `record` bound by `@ConfigurationProperties`, checked by `@Validated` at startup | `config.py` `Settings` dataclass + env vars |
| `config/HttpClientConfig` | An outbound client with **explicit timeouts** (connect 2 s, read 60 s) | `httpx` timeouts in `tickets.py` |
| `web/RequestIdFilter` | A trace id per request: in every log line (MDC) and the response header | `run_id` passed in the LangGraph config, returned as `trace_id` |
| `security/ApiKeyFilter` | A servlet filter (`OncePerRequestFilter`) runs before any controller. **Constant-time** key comparison. Keys are logged only as a SHA-256 fingerprint | A FastAPI dependency or Starlette middleware |
| `ratelimit/TokenBucket` | The token-bucket algorithm, by hand: burst = capacity, sustained rate = refill/s, lazy refill, injected clock | (none: rate limiting belongs at the edge) |
| `ratelimit/RateLimiter` | One bucket per key in a `ConcurrentHashMap` (`computeIfAbsent` is atomic) | (none) |
| `spend/SpendTracker` | A daily **spend cap** from the agent's reported `usage.cost_usd`; resets at 00:00 UTC; unpriced calls counted separately, never as $0 | `cost.py` `CostTracker` + `BudgetExceeded` (per run) |
| `ask/AskRequest`, `DecisionRequest` | DTOs as records + Bean Validation: bad input is a 400 **before** any model spend | Pydantic models in `api.py` |
| `ask/AgentClient` | `RestClient` proxy. **Retry only on connect failure** (the request never arrived); never on a read timeout (`/ask` may already have run tools) | `HttpTicketStore` |
| `ask/AskController` | Spend cap check → forward → record cost; 402 when the cap is used up | `api.py` routes |
| `tickets/TicketStore` | **Idempotency keys**: same key + same body = the original ticket (200); same key + different body = 409. Atomic write (temp file + rename) | `LocalTicketStore` in `tickets.py` |
| `tickets/TicketController` | 201 Created vs 200 replay vs 409 conflict | `create_ticket` statuses `CREATED` / `ALREADY_EXISTS` |
| `web/GlobalExceptionHandler` | `@RestControllerAdvice`: one JSON error shape; passes the agent's own 404/409 through; 502 when the agent is down | `HTTPException` |

## Gotchas we hit (each one is an interview story)

1. **Two constructors, no `@Autowired`**: Spring could not create `RateLimiter` ("No default
   constructor found"). With more than one constructor, mark the one Spring should use.
2. **Constraints on `@RequestHeader` switch Spring to method validation**: errors arrive as
   `HandlerMethodValidationException`, not `MethodArgumentNotValidException`, so both need a handler.
3. **The rate limiter also limits your own services.** The agent calls `/tickets` with its own
   key, and that key's bucket ran dry during a demo. Real systems give internal callers
   separate limits or a separate (mTLS-protected) internal port.
4. **In-memory buckets and spend are per instance.** Three replicas allow 3x the limit and
   3x the spend. Production keeps them in Redis or a database.
5. **A JSON file is not a ticket database.** `synchronized` protects one process. With
   replicas you need a table with a `UNIQUE (idempotency_key)` constraint.

## Design choices worth defending

- **402 for the spend cap.** Rarely used, but it says exactly what happened. 429 is the common alternative.
- **Spend is checked before a call and recorded after it,** so one request can overshoot the
  cap. The Python per-request token limit bounds that overshoot.
- **Structured JSON logs** (`logging.structured.format.console: ecs`). Every line carries the
  gateway `traceId`, and the "agent call done" line also carries the agent's `agent_trace_id`
  (the LangSmith run id when tracing is on), so one id leads you to the trace.
- **Spring Boot 3.5.16, Java 21.** These were the latest 3.x and the LTS when written; Spring Boot 4.x also exists.
