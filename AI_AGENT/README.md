# KEV Analyst (Python agent)

The Python half of the project: data, tools, agent, LangGraph and evals.
See the [root README](../README.md) for the whole picture.

```bash
uv sync                               # install the pinned stack (Python 3.12)
uv run python -m kev_analyst.db       # build data/kev.db from the committed snapshot
uv run pytest                         # unit tests
```

## Run it locally (hands-on)

One command installs everything, builds the DB, runs the tests and starts a read-only explorer:

```bash
cd AI_AGENT
./run_local.sh                 # then open http://127.0.0.1:8765/   (API docs: /docs)
```

Prefer it in the background? From the repo root, `./start.sh` starts the explorer, `./status.sh`
checks it and `./stop.sh` stops it (see [RUNNING_LOCALLY.md](../RUNNING_LOCALLY.md)).

Or step by step:

```bash
uv sync
uv run python -m kev_analyst.db
uv run pytest -v
uv run uvicorn kev_analyst.explorer:app --host 127.0.0.1 --port 8765 --reload
```

The explorer (`src/kev_analyst/explorer.py` + `static/explorer.html`) is a thin, read-only
wrapper over `queries.py`. Try the trap CVE IDs and the filter presets, and watch the shared WHERE
clause in the "Under the hood" panel. It binds to 127.0.0.1 only.

To connect what you click to the code and the lessons, follow **[CODE_TOUR.md](CODE_TOUR.md)**
next to the learning site (`../learning/index.html`).
