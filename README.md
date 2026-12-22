# AI_AGENT_EVAL: KEV Analyst

A question-answering agent over the **CISA Known Exploited Vulnerabilities (KEV)** catalog,
built to learn how production agents are built and how **hallucination is measured and
reduced**.

The app is kept small on purpose. The rigour is in the engineering around it: frozen ground
truth, a code-computed eval suite, separate graders, a calibrated LLM judge, pass@k / pass^k,
and one-variable-at-a-time experiments.

**Why KEV?** Every answer can be checked against ground truth (CVE IDs, dates, vendors,
counts). LLMs are known to invent plausible CVE IDs and dates, so hallucination is easy to
provoke and easy to measure.

## Architecture (target, built up phase by phase)

```mermaid
flowchart LR
    U[Client / static page] -->|X-API-Key| GW

    subgraph Java["gateway/ — Java · Spring Boot (Phases 6–7)"]
        GW[API gateway<br/>auth · rate limit<br/>daily spend cap]
        TK[Ticket service<br/>local JSON store]
    end

    subgraph Py["AI_AGENT/ — Python · FastAPI + LangGraph"]
        API[POST /ask · GET /health]
        G[LangGraph StateGraph<br/>agent → tools → verify]
        T[Tools<br/>get_cve · search_kev · count_kev]
        HITL{{interrupt:<br/>human approval}}
    end

    GW --> API --> G
    G <--> T
    T --> DB[(SQLite<br/>frozen KEV snapshot)]
    G -->|create_ticket| HITL -->|approved| TK
    G -. traces .-> LS[LangSmith]

    subgraph Eval["Eval harness (offline + CI)"]
        TASKS[~40 tasks<br/>expected answers computed<br/>from the snapshot] --> RUN[k trials per task]
        RUN --> GR[graders: exact · groundedness ·<br/>abstention · trajectory · LLM judge]
    end
    RUN --> G
    DB --> TASKS
```

**Language split:** Python owns everything that talks to LangChain and LangGraph (agent, tools,
evals), because that is where the ecosystem lives. Java and Spring Boot own the service edge:
gateway, auth, rate limiting, spend cap, and the side-effecting ticket system. This mirrors a
common production split, where the ML service sits behind a JVM platform layer.

## Repo layout

```
AI_AGENT_EVAL/
├── README.md                  ← you are here
├── learning/                  ← private study site (kept out of this public repo)
├── AI_AGENT/                  ← Python agent project (uv, Python 3.12)
│   ├── pyproject.toml / uv.lock
│   ├── .env.example
│   ├── data/
│   │   ├── kev_2026.12.09.json    frozen snapshot (committed, sha256-checked)
│   │   └── SNAPSHOT.md            provenance + why we never fetch live
│   ├── src/kev_analyst/
│   │   ├── db.py              snapshot → read-only SQLite
│   │   └── queries.py         pure query functions = ground-truth oracle
│   ├── scripts/fetch_snapshot.py  deliberate, never-overwriting snapshot download
│   ├── tests/                 unit + differential oracle tests
│   ├── VERSIONS.md            exact versions + what the docs changed vs memory
│   ├── LEARNING.md            concepts, mental models, gotchas
│   ├── EXPERIMENTS.md         hypothesis → single change → before/after → conclusion
│   └── INTERVIEW_NOTES.md     STAR stories with real numbers
└── gateway/                   Spring Boot gateway + ticket service + Ask UI (Phases 6–7)
```

## Phases

- [x] **0. Data and ground truth**: frozen snapshot, SQLite, query functions, differential tests
- [~] **1. Baseline**: raw LLM, no tools (the control group). Code ready; runs free on local `qwen3:1.7b`. Real run pending your predictions
- [~] **2. First agent** with `create_agent`: tool-design lessons, CVE-ID guard on search (fixed a real wrong-date hallucination: 2/5 -> 10/10). Real run pending your predictions
- [x] **3. Rebuild in LangGraph**: state, checkpointers, streaming. The verify node is your [ME] exercise
- [x] **4. Eval harness**: 44 tasks, graders, k trials, judge calibration. Groundedness and pass@k / pass^k are [ME]
- [~] **5. Hallucination-reduction experiments**: all 7 runnable (`scripts/run_experiment.py`, prompt-injection fixture + defences). Real runs pending your predictions
- [x] **6. Guardrails + human-in-the-loop**: middleware, interrupts, Spring Boot ticket service
- [x] **7. Ship it**: FastAPI + Spring Boot gateway, online eval sampling, trace-to-task flywheel, CI with a pass-rate gate. Dockerfiles + compose (compose validated; images not built locally), Render blueprint (not deployed)
- [ ] **8. Wrap-up**: results table, interview notes

## Quickstart

Run the hands-on explorer in the background (details in [RUNNING_LOCALLY.md](RUNNING_LOCALLY.md)):

```bash
./start.sh --test --open   # tests → start on http://127.0.0.1:8765/ → open Chrome
./status.sh                # running? healthy?
./stop.sh                  # graceful stop
```

Or step by step:

```bash
cd AI_AGENT
uv sync                               # Python 3.12 + pinned stack
uv run python -m kev_analyst.db       # build data/kev.db from the committed snapshot
uv run pytest                         # 90 tests: unit, differential oracle, explorer API
```

Guided code tour: [AI_AGENT/CODE_TOUR.md](AI_AGENT/CODE_TOUR.md).

The interactive study site is private to the author and is not part of this repo.

## Snapshot facts (catalogVersion 2026.12.09, computed by `queries.py`)

| Question | Answer |
|---|---|
| Total entries | 1819 |
| Microsoft entries | 394 |
| Microsoft entries added in 2024 | 36 |
| Known ransomware campaign use | 363 |
| Entries added in 2026 | 335 |
| Top vendors | Microsoft 394 · Cisco 105 · Apple 96 · Adobe 83 · Google 77 |
