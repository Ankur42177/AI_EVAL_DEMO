#!/usr/bin/env bash
# Start the KEV Analyst local explorer in the background.
#
#   ./start.sh            install deps if needed, build the DB if missing, start the server
#   ./start.sh --test     same, but run the unit tests first (refuses to start if they fail)
#   ./start.sh --open     same, then open the explorer and the learning site in Chrome
#   ./start.sh --with-ollama  also start the local Ollama model server (free mode, no API key)
#   ./start.sh --with-gateway also start the agent service (:8000) + Spring Boot gateway (:8080)
#   PORT=9000 ./start.sh  use a different port (default 8765)
#
# Stop it with ./stop.sh. Check it with ./status.sh. Explained in RUNNING_LOCALLY.md
# (and RUNNING_FREE_LOCAL.md for --with-ollama).

set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
APP_DIR="$ROOT/AI_AGENT"
RUN_DIR="$ROOT/.run"
PID_FILE="$RUN_DIR/explorer.pid"
LOG_FILE="$RUN_DIR/explorer.log"
HOST="127.0.0.1"   # loopback only: nothing outside this machine can reach the server
PORT="${PORT:-8765}"

RUN_TESTS=false
OPEN_BROWSER=false
WITH_OLLAMA=false
WITH_GATEWAY=false
for arg in "$@"; do
  case "$arg" in
    --test) RUN_TESTS=true ;;
    --open) OPEN_BROWSER=true ;;
    --with-ollama) WITH_OLLAMA=true ;;
    --with-gateway) WITH_GATEWAY=true ;;
    -h|--help) sed -n '2,13p' "$0"; exit 0 ;;
    *) echo "Unknown option: $arg (try --help)"; exit 2 ;;
  esac
done

# 0. Optional: the local model server for free mode (RUNNING_FREE_LOCAL.md).
#    If Ollama is already running (the Ollama app, brew services, another terminal) we use
#    it and leave it alone. Only a server WE start is recorded in .run/ollama.started, so
#    stop.sh never kills an Ollama you started yourself.
OLLAMA_URL="http://127.0.0.1:11434"
if $WITH_OLLAMA; then
  command -v ollama >/dev/null || { echo "ollama is not installed: brew install ollama"; exit 1; }
  mkdir -p "$RUN_DIR"
  if curl -fsS "$OLLAMA_URL/api/version" >/dev/null 2>&1; then
    echo "-> Ollama is already running at $OLLAMA_URL (not started by this script; left alone)"
  else
    echo "-> Starting Ollama (log: .run/ollama.log)"
    OLLAMA_MAX_LOADED_MODELS=1 OLLAMA_KEEP_ALIVE=10m nohup ollama serve >"$RUN_DIR/ollama.log" 2>&1 &
    echo $! >"$RUN_DIR/ollama.started"
    for _ in $(seq 1 30); do
      curl -fsS "$OLLAMA_URL/api/version" >/dev/null 2>&1 && break
      sleep 0.5
    done
    curl -fsS "$OLLAMA_URL/api/version" >/dev/null 2>&1 \
      || { echo "Ollama did not come up; see .run/ollama.log"; exit 1; }
    echo "-> Ollama ready (pid $(cat "$RUN_DIR/ollama.started"))"
  fi
fi

# 0b. Optional: the two-service stack (Python agent service + Java gateway). All the logic
#     lives in gateway/stack.sh; it has its own pid files, so it is independent of the explorer.
if $WITH_GATEWAY; then
  "$ROOT/gateway/stack.sh" start
fi

# 1. Already running? Then do nothing (starting twice would just fail on the port).
if [[ -f "$PID_FILE" ]] && kill -0 "$(cat "$PID_FILE")" 2>/dev/null; then
  echo "Already running (pid $(cat "$PID_FILE")) at http://$HOST:$PORT/"
  exit 0
fi
rm -f "$PID_FILE"   # stale pid file from a crash or reboot

# 2. Is the port taken by some other program?
if lsof -nP -iTCP:"$PORT" -sTCP:LISTEN >/dev/null 2>&1; then
  echo "Port $PORT is already in use by another program:"
  lsof -nP -iTCP:"$PORT" -sTCP:LISTEN
  echo "Free it, or pick another port:  PORT=9000 ./start.sh"
  exit 1
fi

# 3. Toolchain + dependencies (uv reads pyproject.toml + uv.lock; fast no-op when up to date).
command -v uv >/dev/null || { echo "uv is not installed: brew install uv"; exit 1; }
echo "-> Syncing Python dependencies (uv sync)"
(cd "$APP_DIR" && uv sync --quiet)

# 4. Build the SQLite DB from the committed snapshot if it does not exist yet.
if [[ ! -f "$APP_DIR/data/kev.db" ]]; then
  echo "-> Building data/kev.db from the committed KEV snapshot"
  (cd "$APP_DIR" && uv run --quiet python -m kev_analyst.db)
fi

# 5. Optional: tests first. A failing test means the ground truth is suspect, so do not start.
if $RUN_TESTS; then
  echo "-> Running unit tests"
  (cd "$APP_DIR" && uv run pytest)
fi

# 6. Start uvicorn in the background.
#    We call the venv's uvicorn directly (not "uv run uvicorn") so the PID we record IS the
#    server process; stop.sh can then signal it without leaving an orphan behind.
mkdir -p "$RUN_DIR"
echo "-> Starting explorer on http://$HOST:$PORT/ (log: .run/explorer.log)"
cd "$APP_DIR"
nohup "$APP_DIR/.venv/bin/uvicorn" kev_analyst.explorer:app \
  --host "$HOST" --port "$PORT" >"$LOG_FILE" 2>&1 &
echo $! >"$PID_FILE"

# 7. Wait until /health answers (up to ~15 s), so "started" really means "ready".
for _ in $(seq 1 30); do
  if curl -fsS "http://$HOST:$PORT/health" >/dev/null 2>&1; then
    echo "Ready. pid $(cat "$PID_FILE")"
    echo "  Explorer:      http://$HOST:$PORT/"
    echo "  Learning site: file://$ROOT/learning/index.html"
    if $WITH_GATEWAY; then echo "  Ask the agent: http://127.0.0.1:8080/   (Ask UI via the Spring Boot gateway)"; fi
    echo "  Stop with:     ./stop.sh"
    if $OPEN_BROWSER; then
      open -a "Google Chrome" "http://$HOST:$PORT/" "$ROOT/learning/index.html" 2>/dev/null \
        || open "http://$HOST:$PORT/"
    fi
    exit 0
  fi
  if ! kill -0 "$(cat "$PID_FILE")" 2>/dev/null; then break; fi   # died during startup
  sleep 0.5
done

echo "The server did not become healthy. Last lines of .run/explorer.log:"
tail -20 "$LOG_FILE"
kill "$(cat "$PID_FILE")" 2>/dev/null || true
rm -f "$PID_FILE"
exit 1
