#!/usr/bin/env bash
# Is the KEV Analyst explorer running and healthy? Explained in RUNNING_LOCALLY.md.

ROOT="$(cd "$(dirname "$0")" && pwd)"
PID_FILE="$ROOT/.run/explorer.pid"
PORT="${PORT:-8765}"

if [[ -f "$PID_FILE" ]] && kill -0 "$(cat "$PID_FILE")" 2>/dev/null; then
  echo "Process: running (pid $(cat "$PID_FILE"))"
else
  echo "Process: not running"
fi

if health="$(curl -fsS "http://127.0.0.1:$PORT/health" 2>/dev/null)"; then
  echo "Health:  OK  $health"
  echo "URL:     http://127.0.0.1:$PORT/"
else
  echo "Health:  no answer on http://127.0.0.1:$PORT/health"
fi

echo "Log:     $ROOT/.run/explorer.log (last 5 lines below)"
tail -5 "$ROOT/.run/explorer.log" 2>/dev/null || echo "         (no log yet)"
