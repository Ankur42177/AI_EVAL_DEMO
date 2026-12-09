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

## Phases 1-2: run the baseline and the first agent

The code is ready and tested offline. A real run needs an API key and your written predictions.

```bash
uv run python scripts/run_phase1.py --dry-run          # free: questions, expected answers, cost estimate
cp .env.example .env                                    # then set ANTHROPIC_API_KEY
mkdir -p runs/phase1 && cp evals/templates/PREDICTIONS_phase1.md runs/phase1/PREDICTIONS.md   # fill it in!
uv run python scripts/run_phase1.py --limit 3          # a few real calls (budget-capped, cached)
uv run python scripts/run_phase1.py                    # all 15
uv run python scripts/label_phase1.py                  # label each answer yourself

mkdir -p runs/phase2 && cp evals/templates/PREDICTIONS_phase2.md runs/phase2/PREDICTIONS.md
uv run python scripts/run_phase2.py --show 3           # the agent, with 3 full trajectories
uv run python scripts/label_phase1.py --phase phase2
```
