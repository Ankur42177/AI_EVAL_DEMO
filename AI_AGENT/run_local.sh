#!/usr/bin/env bash
# Run the KEV Analyst project locally: install, build the DB, run the tests, start the explorer.
# Usage: ./run_local.sh            (from the AI_AGENT/ folder)
#        PORT=9000 ./run_local.sh  (pick another port)
set -euo pipefail
cd "$(dirname "$0")"
PORT="${PORT:-8765}"

echo "==> 1/4 Installing the pinned stack (uv sync)"
uv sync

echo "==> 2/4 Building data/kev.db from the committed snapshot (read-only for the app)"
uv run python -m kev_analyst.db

echo "==> 3/4 Running the unit tests"
uv run pytest -v

echo "==> 4/4 Starting the explorer at http://127.0.0.1:${PORT}/  (Ctrl+C to stop)"
echo "    API docs: http://127.0.0.1:${PORT}/docs"
exec uv run uvicorn kev_analyst.explorer:app --host 127.0.0.1 --port "${PORT}" --reload
