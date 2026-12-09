# Code tour: see the learning in the code

Use this side by side with the learning site (`learning/index.html`) and the local explorer.
Start the explorer in one of two ways, then open http://127.0.0.1:8765/:

- `AI_AGENT/run_local.sh`: in the foreground (sync, build DB, tests, then serve; Ctrl+C stops it), or
- `./start.sh` / `./stop.sh` at the repo root: in the background (see `RUNNING_LOCALLY.md`).

For each idea there are three steps: **read** a few lines, **look for** one thing, **try it** with one
click or one command. Line numbers match Phase 0. If they drift, search for the function name.

## How a request flows

```
 Browser (explorer.html)
    │  GET /api/count?vendor=Microsoft&added_after=2024-01-01&added_before=2024-12-31
    ▼
 FastAPI  (src/kev_analyst/explorer.py)        ← thin wrapper, adds NO query logic
    │  calls count_kev(conn, vendor=..., ...)
    ▼
 queries.py  (src/kev_analyst/queries.py)      ← the ground truth: tools + graders use this too
    │  _where() builds ONE shared WHERE clause
    ▼
 SQLite, opened read-only  (data/kev.db)       ← rebuilt from data/kev_2026.12.09.json
```

Later phases add boxes, but the bottom two never change. That stability is the point.

---

## Phase 0: data and ground truth

Learning site: **Phase 0** (`learning/index.html#/phase/0`)

### 1. A frozen snapshot, pinned by a hash
- **Read:** `src/kev_analyst/db.py:19` (`SNAPSHOT_SHA256`) and `db.py:43` (`load_snapshot`).
- **Look for:** the loader *refuses* a modified file (`db.py:50`). Ground truth must never change silently.
- **Try it:** `uv run pytest tests/test_snapshot.py -v`. Watch `test_hash_guard_rejects_tampered_snapshot`.
- **Explorer:** the pills at the top of the page show `catalogVersion` and the sha256.
- **Why it matters:** an eval is an experiment. If the data moves between two runs, you can't tell whether
  your change helped. Details: `data/SNAPSHOT.md`.

### 2. Source vs derived artifact
- **Read:** `db.py:56` (`build_db`) and the `.gitignore` line `*.db`.
- **Look for:** the JSON is committed and the `.db` is not. The DB is rebuilt from the JSON every time.
- **Try it:** `rm data/kev.db && uv run python -m kev_analyst.db`. You get the same 1,819 rows back.
- **Java analogy:** JSON = Flyway migration in git, `.db` = the database it creates.

### 3. Read-only database (least privilege)
- **Read:** `db.py:88` (`connect`). Line 92 opens SQLite with `mode=ro`.
- **Look for:** nothing in the app *can* write, even by mistake or via a tricked model (prompt injection, Phase 5).
- **Try it:** `uv run pytest tests/test_queries.py -k read_only -v`.
- **Java analogy:** giving a reporting service a DB user with only `SELECT` grants.

### 4. Filter semantics, written down
- **Read:** the docstring at `src/kev_analyst/queries.py:8`, then `_where()` at `queries.py:53`.
- **Look for:** vendor is an *exact* match in any case (`COLLATE NOCASE`, `queries.py:66`). Product and keyword
  use *contains*. Dates are inclusive on both ends.
- **Try it (explorer):** the presets `vendor=Micro (exact match → 0)` and `vendor=microsoft (→ 394)`.
- **Try it (tests):** `uv run pytest tests/test_queries.py -k "vendor or date" -v`.
- **Why it matters:** if the grader used "contains" and the tool used "exact", every vendor question would fail.
  That is a **grader bug**, not an agent bug (Phase 4 teaches you to tell them apart).

### 5. One shared WHERE clause, so count == len(search)
- **Read:** `search_kev` (`queries.py:98`) and `count_kev` (`queries.py:119`). Both call `_where()`.
- **Look for:** there is no second copy of the filter logic that could drift.
- **Try it (explorer):** run any filter. The **Under the hood** panel shows the exact WHERE clause and params.
- **Try it (tests):** `uv run pytest tests/test_oracle.py -k unlimited -v`.

### 6. Ground truth computed by code, checked by a second implementation
- **Read:** `tests/test_oracle.py:14` (`py_filter`), a pure-Python re-implementation over the raw JSON.
- **Look for:** `test_sql_matches_python` (`test_oracle.py:62`) compares SQL vs Python on 17 filter combinations.
- **Try it:** `uv run pytest tests/test_oracle.py -v`.
- **Explorer:** the preset `Microsoft added in 2024 (expect 36)`. Nobody typed in "36"; code computed it.
- **Why it matters:** expected answers typed by hand get miscounted and go stale. Code answers regenerate
  from the snapshot. The risk is a bug shared by tool and grader, so we test the oracle against an
  independent implementation (**differential testing**).

### 7. Explicit NOT_FOUND vs INVALID_ID
- **Read:** `normalize_cve_id` (`queries.py:27`), `get_cve` (`queries.py:89`), and the endpoint
  `src/kev_analyst/explorer.py:101`.
- **Look for:** three distinct outcomes: `FOUND`, `NOT_FOUND` (well-formed, not in KEV), `INVALID_ID` (not a CVE ID).
- **Try it (explorer):** the three trap buttons: real `CVE-2021-44228`, fake `CVE-2099-12345`, malformed `cve 2021 44228`.
- **Why it matters:** a tool that returns an empty string leaves the model guessing, and guessing is how
  invented CVE IDs and dates happen. Phase 2 tools return these exact statuses.

### 8. Helpful errors instead of silent failures
- **Read:** `_check_date` (`queries.py:36`). Note the length check at line 43: Python's
  `date.fromisoformat("20240101")` would otherwise accept a date with no dashes.
- **Try it (explorer):** the preset `Bad date (→ 400 error)`. The message tells you the format to use.
- **Why it matters:** in Phase 2 this message goes back to the model as a tool error, so it can fix its own call.

### 9. The explorer itself
- **Read:** `src/kev_analyst/explorer.py`. Every endpoint is a few lines that call `queries.py`.
- **Look for:** `get_conn()` (`explorer.py:34`) is a FastAPI dependency. Tests swap it for a temp DB
  (`tests/test_explorer.py`). That's the same idea as a Spring `@Bean` replaced with `@MockBean`/`@TestConfiguration`.
- **Try it:** http://127.0.0.1:8765/docs (FastAPI's auto-generated OpenAPI UI, like springdoc's Swagger UI).

---

## How this tour will grow

| Phase | New code to read | What you'll try in the explorer / terminal |
|---|---|---|
| 1 | `baseline.py`: raw model, no tools | Compare its answers to the explorer's ground truth; label hallucinations |
| 2 | `tools.py`: `get_cve`, `search_kev`, `count_kev` wrapping `queries.py` | The same FOUND / NOT_FOUND / error contract, now read by the model |
| 3 | `graph.py`: StateGraph `agent → tools → verify` | Step through a trajectory; see the verify node reject an ungrounded number |
| 4 | `evals/`: tasks, graders, pass@k | Re-run one failing task; check the expected answer here |
| 5 | `EXPERIMENTS.md` | One variable per run; before/after tables |
| 6 | middleware + `create_ticket` + interrupt | Approve / edit / reject a ticket |
| 7 | FastAPI `/ask` + Spring Boot `gateway/` | Call the agent through the Java gateway (API key, rate limit, spend cap) |

## Command cheat sheet

```bash
./run_local.sh                                   # everything: sync, build DB, tests, start explorer (foreground)
(cd .. && ./start.sh)                            # repo root script: explorer in the background
(cd .. && ./stop.sh)                             # stop it
uv run pytest -v                                 # all tests
uv run pytest tests/test_oracle.py -v            # the differential (oracle) test
uv run pytest tests/test_explorer.py -v          # the HTTP layer adds no logic of its own
uv run python -m kev_analyst.db                  # rebuild data/kev.db from the snapshot
uv run uvicorn kev_analyst.explorer:app --host 127.0.0.1 --port 8765 --reload
```
