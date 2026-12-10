#!/usr/bin/env bash
# Stop the KEV Analyst local explorer started by ./start.sh.
#
#   ./stop.sh   graceful stop (SIGTERM), force-kill after 10 s if it does not exit
#               also stops Ollama, but ONLY if ./start.sh --with-ollama started it
#               also stops the agent service + gateway if ./start.sh --with-gateway started them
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

# 2b. The two-service stack (gateway first, then the agent service). No-op if not running.
if [[ -f "$ROOT/.run/gateway.pid" || -f "$ROOT/.run/agent-service.pid" ]]; then
  "$ROOT/gateway/stack.sh" stop
fi

# 3. Ollama: stop it only if start.sh --with-ollama started it (marker file holds its pid).
OLLAMA_MARK="$ROOT/.run/ollama.started"
if [[ -f "$OLLAMA_MARK" ]]; then
  opid="$(cat "$OLLAMA_MARK")"
  if kill -0 "$opid" 2>/dev/null && ps -o command= -p "$opid" | grep -q "ollama"; then
    echo "Stopping Ollama (started by start.sh)."
    stop_pid "$opid"
  fi
  rm -f "$OLLAMA_MARK"
elif curl -fsS -m 2 "http://127.0.0.1:11434/api/version" >/dev/null 2>&1; then
  echo "Ollama is running but was not started by start.sh; leaving it alone."
fi
