#!/usr/bin/env bash
# Stop the KEV Analyst local explorer started by ./start.sh.
#
#   ./stop.sh   graceful stop (SIGTERM), force-kill after 10 s if it does not exit
#
# Safe to run twice: if nothing is running it says so and exits 0. Explained in RUNNING_LOCALLY.md.

set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
PID_FILE="$ROOT/.run/explorer.pid"
PORT="${PORT:-8765}"

stop_pid() {
  local pid="$1"
  echo "-> Sending SIGTERM to pid $pid (graceful shutdown)"
  kill -TERM "$pid" 2>/dev/null || return 0
  for _ in $(seq 1 20); do                      # wait up to 10 s
    kill -0 "$pid" 2>/dev/null || { echo "Stopped."; return 0; }
    sleep 0.5
  done
  echo "-> Still alive after 10 s, sending SIGKILL"
  kill -KILL "$pid" 2>/dev/null || true
}

# 1. Normal path: the pid file written by start.sh.
if [[ -f "$PID_FILE" ]]; then
  pid="$(cat "$PID_FILE")"
  if kill -0 "$pid" 2>/dev/null; then
    stop_pid "$pid"
  else
    echo "Pid file was stale (pid $pid is not running)."
  fi
  rm -f "$PID_FILE"
fi

# 2. Fallback: pid file lost but our server still holds the port. Only kill a process whose
#    command line is OUR app, never an unrelated program that happens to use the port.
for pid in $(lsof -nP -t -iTCP:"$PORT" -sTCP:LISTEN 2>/dev/null || true); do
  if ps -o command= -p "$pid" | grep -q "kev_analyst.explorer"; then
    echo "Found an explorer still listening on port $PORT without a pid file."
    stop_pid "$pid"
  fi
done

if ! lsof -nP -iTCP:"$PORT" -sTCP:LISTEN >/dev/null 2>&1; then
  echo "Explorer is not running (port $PORT is free)."
fi
