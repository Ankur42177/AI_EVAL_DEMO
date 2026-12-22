# Running the project locally

**In one sentence:** `./start.sh` starts the KEV explorer web app in the background,
`./status.sh` tells you whether it is up, and `./stop.sh` shuts it down cleanly.

**Why should I care?** Reading about an agent's tools is abstract. Clicking a button and seeing
the exact SQL filter, the `NOT_FOUND` result and the row count makes Phase 0 concrete. Later
phases plug the agent into this same code.

---

## Quick start

```bash
cd ~/Desktop/AI_AGENT_EVAL

./start.sh --open     # start + open the explorer and the learning site in Chrome
./status.sh           # is it running? is it healthy?
./stop.sh             # stop it
```

| Command | What it does |
|---|---|
| `./start.sh` | Installs dependencies if needed, builds the database if missing, starts the server |
| `./start.sh --test` | Same, but runs the 70+ unit tests first and refuses to start if any fail |
| `./start.sh --open` | Same, then opens both pages in Chrome |
| `PORT=9000 ./start.sh` | Uses port 9000 instead of 8765 (use the same `PORT=` for stop/status) |
| `./status.sh` | Shows process state, `/health` answer and the last log lines |
| `./stop.sh` | Graceful stop. Safe to run twice |

What you get:

- **Explorer:** <http://127.0.0.1:8765/>, a small web page over the Phase 0 query functions.
- **Learning site:** `learning/index.html`. It is a plain file and **does not need the server**.
  Double-click it, or let `--open` open it.

> First time only: you need `uv` (`brew install uv`). `start.sh` installs Python 3.12 and all
> packages into `AI_AGENT/.venv` for you.

---

## What happens when you run `./start.sh`

```
./start.sh
   │
   ├─ 1. Already running?  ── yes ─▶ print the URL and exit (never start twice)
   │        (reads .run/explorer.pid and checks that process is alive)
   │
   ├─ 2. Port 8765 taken by something else? ── yes ─▶ show who has it, exit with an error
   │
   ├─ 3. uv sync            installs exactly the versions pinned in uv.lock
   │
   ├─ 4. data/kev.db missing? ─▶ build it from data/kev_2026.12.09.json
   │
   ├─ 5. (--test) uv run pytest ── fail ─▶ stop here; don't serve suspect ground truth
   │
   ├─ 6. start uvicorn in the background (nohup … &)
   │        save its process id   ─▶ .run/explorer.pid
   │        send its output       ─▶ .run/explorer.log
   │
   └─ 7. poll GET /health every 0.5 s (up to 15 s)
            healthy   ─▶ print URLs, exit 0
            unhealthy ─▶ print the last 20 log lines, kill it, exit 1
```

### The ideas behind each step, in plain words

- **Background process (`nohup … &`).** `&` runs the server without holding your terminal.
  `nohup` keeps it alive if you close the terminal. So the script finishes, but the server keeps
  running.
- **PID file (`.run/explorer.pid`).** Every running program has a process id (PID). We write it
  to a file so `stop.sh` knows exactly which process to stop, without guessing.
- **Why we call `.venv/bin/uvicorn` directly, not `uv run uvicorn`.** `uv run` starts uvicorn
  as a *child* process. The PID we would save would be `uv`'s, not the server's. Calling the
  venv's `uvicorn` directly makes the saved PID the real server.
- **Readiness check (`/health`).** "The process exists" is not the same as "the app can answer
  requests". The script waits for a real HTTP answer before saying "Ready". Kubernetes does the
  same with readiness probes.
- **Loopback only (`127.0.0.1`).** The server listens only on your own machine. Nobody on your
  Wi-Fi can reach it. `0.0.0.0` would expose it to the network.
- **Idempotent.** Running `start.sh` twice does no harm: the second run sees the live PID and
  just prints the URL. Running `stop.sh` twice is also fine.

---

## What happens when you run `./stop.sh`

```
./stop.sh
   │
   ├─ 1. read .run/explorer.pid
   │        alive? ─▶ SIGTERM ("please shut down"), wait up to 10 s
   │                  still alive? ─▶ SIGKILL ("stop now")
   │        delete the pid file
   │
   └─ 2. fallback: pid file lost but port 8765 still held?
            only if that process's command line contains "kev_analyst.explorer"
            ─▶ stop it the same way (never kill an unrelated program)
```

- **SIGTERM vs SIGKILL.** SIGTERM asks the program to finish in-flight requests and close
  connections. That is a *graceful shutdown*. SIGKILL ends it immediately with no cleanup. We
  always try the polite one first.
- **Why the fallback checks the command line.** Port 8765 could be used by some other program.
  Killing "whatever is on the port" is how scripts cause accidents, so we only stop our own app.

---

## Java / Spring Boot analogy

| This project | Spring Boot equivalent |
|---|---|
| `uvicorn kev_analyst.explorer:app` | `java -jar app.jar` (embedded Tomcat/Netty) |
| FastAPI `app` object | your `@SpringBootApplication` + `@RestController`s |
| `uv.lock` + `uv sync` | `pom.xml` with pinned versions + `mvn dependency:resolve` |
| `.run/explorer.pid` | `ApplicationPidFileWriter` writing `application.pid` |
| `GET /health` | Spring Boot Actuator `/actuator/health` |
| SIGTERM → graceful stop | `server.shutdown=graceful` + `spring.lifecycle.timeout-per-shutdown-phase` |
| `--host 127.0.0.1` | `server.address=127.0.0.1` |

---

## The full stack: agent service + Spring Boot gateway (`--with-gateway`)

**In one sentence:** `./start.sh --with-gateway` also starts the Python agent service on
:8000 and the Java gateway on :8080, and `./stop.sh` stops them. No API key needed: the agent
uses `AGENT_MODEL=fake`, a rule-based stand-in model, unless you set another one.

```bash
./start.sh --with-gateway          # first run builds the jar with Maven (~20 s)
curl -s -X POST http://127.0.0.1:8080/api/ask \
  -H 'X-API-Key: dev-key-change-me' -H 'Content-Type: application/json' \
  -d '{"question":"When was CVE-2021-44228 added?"}'
./stop.sh                          # stops gateway first, then the agent service
gateway/stack.sh status            # just the two services
```

```
you ──curl──► gateway :8080 (Java)                    agent service :8000 (Python)
              ├─ X-API-Key check        (401)          ├─ input guard (blocks empty/huge questions)
              ├─ token bucket per key   (429)          ├─ create_agent loop: model ⇄ KEV tools
              ├─ daily spend cap        (402)  ──────► ├─ create_ticket ⇒ PAUSE for human approval
              └─ /tickets (idempotent) ◄────────────── └─ output check (no fake "ticket created")
```

Try the human-approval flow (Phase 6):

```bash
K='X-API-Key: dev-key-change-me'; J='Content-Type: application/json'
curl -s -X POST localhost:8080/api/ask -H "$K" -H "$J" \
  -d '{"question":"Open a ticket for CVE-2021-44228","thread_id":"demo"}'      # status: pending_approval
curl -s -X POST localhost:8080/api/tickets/pending/demo/decision -H "$K" -H "$J" \
  -d '{"decision":"approve"}'                                                  # or reject / edit
curl -s localhost:8080/tickets -H "$K"                                         # the ticket exists now
```

How `gateway/stack.sh` starts and stops things (same ideas as the explorer above):

- **Two pid files**, `.run/agent-service.pid` and `.run/gateway.pid`, each holding the real
  server's PID. Logs go to `.run/agent-service.log` and `.run/gateway.log`.
- **The jar is rebuilt only when needed:** if any file in `gateway/src` or `pom.xml` is newer
  than `gateway/target/kev-gateway.jar`.
- **Readiness:** it waits for `GET :8000/health` and `GET :8080/actuator/health`. If either
  fails it prints the log tail and stops both.
- **Stop order:** gateway first (the front door closes, so no new requests), then the agent.
  Both get SIGTERM, then SIGKILL after 10 s. Spring finishes in-flight requests
  (`server.shutdown=graceful`).
- **Gotcha we hit:** `(cd X && nohup server &)` backgrounds the whole `cd && nohup` list, so
  `$!` was a bash subshell, not the server, and stop orphaned the real server. The script now
  runs `cd X;` first and backgrounds only the server command.

To use a real model behind the gateway: `AGENT_MODEL=ollama:<model> ./start.sh --with-ollama --with-gateway`
(see RUNNING_FREE_LOCAL.md), or `AGENT_MODEL=anthropic:claude-haiku-5-5` with a key in `AI_AGENT/.env`.

Containers instead of scripts: `docker compose up --build` (needs Docker running), same curl commands.

---

## Ask the agent (UI)

**In one sentence:** with the full stack running, open <http://127.0.0.1:8080/> for a chat page
where you ask questions and see *how* the agent answered: every tool call and its result.

```bash
AGENT_MODEL=ollama:qwen3:1.7b ./start.sh --with-ollama --with-gateway   # free local model (~1.5 GB)
# or: ./start.sh --with-gateway                                       # AGENT_MODEL=fake, instant
open http://127.0.0.1:8080/
```

What the page shows for each answer:

| Part | What it means | Where it comes from |
|---|---|---|
| Badge | Answered from tool results / Abstained / Answered **without** a tool / Needs approval / Blocked | `status` + the tool results' `status` fields (a simple heuristic in the page) |
| Cited CVE chips | CVE IDs in the answer that also appear in this run's tool output | `cited_cve_ids` from the agent service |
| Evidence list | One line per tool call: name, args, and the key facts it returned | `tool_calls[].output` |
| How the agent got here | The trajectory: question → `AIMessage.tool_calls` → `ToolMessage` → answer | `tool_calls` (full results expandable) |
| Meta line | trace id (matches LangSmith when tracing is on), latency, model calls, tokens, cost | `trace_id`, `usage` |
| Concept link | The lesson for what just happened, in your private learning site | — |

- **Example chips** load the trap questions: a fake CVE, a real CVE that is not in KEV, a count,
  a false premise, an out-of-scope CVSS question, a follow-up, and a ticket request.
- **Conversations:** the page keeps one `thread_id` per conversation, so follow-ups ("And what
  is its due date?") work. **New conversation** starts a fresh thread.
- **Human approval:** "Open a ticket…" pauses the agent. Approve, edit the summary, or reject
  with a reason; the decision goes to `POST /api/tickets/pending/{thread}/decision`.
- **Errors explained:** 401 (bad key, see Settings), 429 (rate limit: the button counts down
  `Retry-After`), 402 (spend cap), 409 (decide the pending ticket first), 502 (agent down),
  504 (agent too slow: the gateway's `read-timeout` is 180 s), 500 with a local model (is Ollama running?).
- **Header pills** read `GET /status`, a gateway endpoint outside `/api/**`: no key, no
  rate-limit token, and it reports the agent's model.
- Local models are slow: expect 30–120 s per question on a 16 GB Mac; the card shows elapsed seconds.

The page is one static file, `gateway/src/main/resources/static/index.html`, served by Spring
Boot from the classpath (no frontend framework). Same origin as `/api`, so no CORS setup.

---

## Online eval and the data flywheel (Phase 7)

The agent service grades a random sample of live answers **after** it has replied, so you
never wait for a grader:

| Setting | Default | Meaning |
|---|---|---|
| `ONLINE_EVAL_RATE` | `0.1` | share of answered `/ask` requests that get graded (0 = off, 1 = all) |
| `ONLINE_EVAL_DIR` | `AI_AGENT/runs/online/` | one `<date>.jsonl` per day (git-ignored: it holds real questions) |
| `JUDGE_MODEL` | unset | if set, the LLM faithfulness judge also runs (costs money unless it is `ollama:*`) |

```bash
curl -s localhost:8000/online-eval/summary                    # graded, flagged, per-check counts
ONLINE_EVAL_RATE=1 AGENT_MODEL=ollama:qwen3:1.7b gateway/stack.sh start   # grade every answer while testing
cd AI_AGENT && uv run python scripts/trace_to_task.py --latest-flagged   # a flagged answer becomes an eval task
uv run python scripts/run_evals.py --agent graph --suite traces           # run the harvested tasks
```

## Troubleshooting

| Symptom | Fix |
|---|---|
| `Port 8765 is already in use` | Another program has it. `PORT=9000 ./start.sh`, or close that program |
| `uv is not installed` | `brew install uv` |
| `did not become healthy` | Read the printed log lines. Usually an import error; run `cd AI_AGENT && uv run pytest` |
| Page loads but shows old data | Delete `AI_AGENT/data/kev.db` and start again; it is rebuilt from the snapshot |
| Learning site is blank | Open it in Chrome, not a preview pane. Check the browser console (⌥⌘J) |
| `java is not installed` / `maven is not installed` | `brew install openjdk maven` (Java 21+) |
| Gateway answers `502 agent_unavailable` | The agent service is down: `gateway/stack.sh status`, read `.run/agent-service.log` |
| `429 rate_limited` while testing | 5-request burst per key, then 1 every 2 s. Wait, or raise `GATEWAY_RATE_LIMIT_CAPACITY` |

Files the scripts create (`.run/`, `AI_AGENT/data/kev.db`) are git-ignored. They are local
runtime state, not source.

## What is running, and where to read the code

- `AI_AGENT/src/kev_analyst/explorer.py`: the FastAPI app (read-only endpoints)
- `AI_AGENT/src/kev_analyst/queries.py`: the query functions it calls (the ground truth)
- `AI_AGENT/src/kev_analyst/db.py`: builds the DB and opens it **read-only**
- `AI_AGENT/CODE_TOUR.md`: a guided tour linking each concept to a file and line
- `AI_AGENT/src/kev_analyst/api.py` + `service.py`: the agent service (guards, limits, human approval)
- `AI_AGENT/src/kev_analyst/tickets.py`: the side-effecting `create_ticket` tool + idempotency
- `gateway/`: the Spring Boot gateway; `gateway/README.md` maps each class to its concept
