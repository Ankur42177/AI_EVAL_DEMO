#!/usr/bin/env bash
# Start / stop the two-service stack: Python agent service (FastAPI, :8000) + Spring Boot
# gateway (:8080). Called by ../start.sh --with-gateway and ../stop.sh; usable on its own:
#
#   gateway/stack.sh start     build the jar if needed, start both, wait for /health
#   gateway/stack.sh stop      graceful stop of both (SIGTERM, then SIGKILL after 10 s)
#   gateway/stack.sh status
#
# Defaults need NO API key: AGENT_MODEL=fake (rule-based model). Override, e.g.:
#   AGENT_MODEL=ollama:qwen3:8b gateway/stack.sh start
# The gateway's demo API key is "dev-key-change-me" (GATEWAY_API_KEYS to change it).
# Explained in ../RUNNING_LOCALLY.md, section "The full stack".

set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
RUN_DIR="$ROOT/.run"
AGENT_DIR="$ROOT/AI_AGENT"
GW_DIR="$ROOT/gateway"
JAR="$GW_DIR/target/kev-gateway.jar"
AGENT_PORT="${AGENT_PORT:-8000}"
GW_PORT="${GW_PORT:-8080}"
SERVICE_KEY="${AGENT_SERVICE_KEY:-agent-service-key}"   # the agent's own key for the ticket API

alive() { [[ -f "$1" ]] && kill -0 "$(cat "$1")" 2>/dev/null; }

wait_healthy() {  # url pidfile name
  for _ in $(seq 1 60); do
    curl -fsS "$1" >/dev/null 2>&1 && { echo "   $3 ready (pid $(cat "$2"))"; return 0; }
    alive "$2" || break
    sleep 0.5
  done
  echo "   $3 did not become healthy. Last log lines:"; tail -15 "$RUN_DIR/$3.log"
  return 1
}

stop_pidfile() {  # pidfile name
  alive "$1" || { rm -f "$1"; return 0; }
  local pid; pid="$(cat "$1")"
  echo "-> Stopping $2 (pid $pid, SIGTERM)"
  kill -TERM "$pid" 2>/dev/null || true
  for _ in $(seq 1 20); do kill -0 "$pid" 2>/dev/null || { rm -f "$1"; return 0; }; sleep 0.5; done
  echo "   still alive after 10 s: SIGKILL"; kill -KILL "$pid" 2>/dev/null || true; rm -f "$1"
}

start() {
  mkdir -p "$RUN_DIR"
  command -v java >/dev/null || { echo "java is not installed (needs 21+): brew install openjdk"; exit 1; }
  command -v mvn  >/dev/null || { echo "maven is not installed: brew install maven"; exit 1; }
  for port in "$AGENT_PORT" "$GW_PORT"; do
    if lsof -nP -iTCP:"$port" -sTCP:LISTEN >/dev/null 2>&1 && ! alive "$RUN_DIR/agent-service.pid" && ! alive "$RUN_DIR/gateway.pid"; then
      echo "Port $port is in use by another program:"; lsof -nP -iTCP:"$port" -sTCP:LISTEN; exit 1
    fi
  done

  if ! alive "$RUN_DIR/agent-service.pid"; then
    (cd "$AGENT_DIR" && uv sync --quiet)
    echo "-> Starting agent service on :$AGENT_PORT (AGENT_MODEL=${AGENT_MODEL:-fake}, log: .run/agent-service.log)"
    # GOTCHA: in "cd X && nohup cmd &" the & backgrounds the WHOLE "cd && nohup" list, so $!
    # is a bash subshell, not the server, and stop would orphan the server. cd first (";"),
    # then background only the server command itself.
    (cd "$AGENT_DIR"; AGENT_MODEL="${AGENT_MODEL:-fake}" \
      TICKET_SERVICE_URL="http://127.0.0.1:$GW_PORT" TICKET_SERVICE_API_KEY="$SERVICE_KEY" \
      nohup "$AGENT_DIR/.venv/bin/uvicorn" kev_analyst.api:app --host 127.0.0.1 --port "$AGENT_PORT" \
      </dev/null >"$RUN_DIR/agent-service.log" 2>&1 &
      echo $! >"$RUN_DIR/agent-service.pid")
  fi

  if ! alive "$RUN_DIR/gateway.pid"; then
    # Rebuild only when a source file is newer than the jar (mvn package takes ~20 s).
    if [[ ! -f "$JAR" ]] || [[ -n "$(find "$GW_DIR/src" "$GW_DIR/pom.xml" -newer "$JAR" -print -quit)" ]]; then
      echo "-> Building gateway jar (mvn -q package -DskipTests)"
      (cd "$GW_DIR" && mvn -q package -DskipTests)
    fi
    echo "-> Starting gateway on :$GW_PORT (log: .run/gateway.log)"
    (cd "$GW_DIR"; SERVER_PORT="$GW_PORT" \
      GATEWAY_AGENT_BASE_URL="http://127.0.0.1:$AGENT_PORT" \
      GATEWAY_API_KEYS="${GATEWAY_API_KEYS:-dev-key-change-me},$SERVICE_KEY" \
      GATEWAY_TICKETS_PATH="$RUN_DIR/gateway-tickets.json" \
      nohup java -jar "$JAR" --server.address=127.0.0.1 </dev/null >"$RUN_DIR/gateway.log" 2>&1 &
      echo $! >"$RUN_DIR/gateway.pid")
  fi

  wait_healthy "http://127.0.0.1:$AGENT_PORT/health" "$RUN_DIR/agent-service.pid" agent-service || { stop; exit 1; }
  wait_healthy "http://127.0.0.1:$GW_PORT/actuator/health" "$RUN_DIR/gateway.pid" gateway || { stop; exit 1; }
  cat <<EOF
   Ask UI:  http://127.0.0.1:$GW_PORT/   (chat page served by the gateway; demo key dev-key-change-me)
   Try it:
     curl -s -X POST http://127.0.0.1:$GW_PORT/api/ask -H 'X-API-Key: dev-key-change-me' \\
       -H 'Content-Type: application/json' -d '{"question":"When was CVE-2021-44228 added?"}'
EOF
}

stop() {
  stop_pidfile "$RUN_DIR/gateway.pid" gateway          # front door first: no new requests
  stop_pidfile "$RUN_DIR/agent-service.pid" agent-service
}

status() {
  for name in agent-service gateway; do
    if alive "$RUN_DIR/$name.pid"; then echo "$name: running (pid $(cat "$RUN_DIR/$name.pid"))"
    else echo "$name: not running"; fi
  done
}

case "${1:-}" in
  start) start ;;
  stop) stop ;;
  status) status ;;
  *) echo "usage: $0 start|stop|status"; exit 2 ;;
esac
