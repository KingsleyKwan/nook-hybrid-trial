#!/usr/bin/env bash
# Stop llama-server. Leaves model weights on disk.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
PIDFILE="$ROOT/logs/llama-server.pid"

stop_pid() {
  local pid="$1"
  if ! kill -0 "$pid" 2>/dev/null; then
    return 0
  fi
  kill "$pid" 2>/dev/null || true
  for _ in $(seq 1 20); do
    if ! kill -0 "$pid" 2>/dev/null; then
      echo "Stopped pid $pid"
      return 0
    fi
    sleep 0.25
  done
  echo "PID $pid still running, sending SIGKILL"
  kill -9 "$pid" 2>/dev/null || true
}

if [[ -f "$PIDFILE" ]]; then
  PID="$(cat "$PIDFILE")"
  stop_pid "$PID"
  rm -f "$PIDFILE"
else
  echo "No pidfile; checking for leftover llama-server on port ${NOOK_LLM_PORT:-9931}"
fi

pkill -f "llama-server .*Qwen2.5-7B-Instruct-Q4_K_M.gguf" 2>/dev/null || true
echo "Server stopped. Model weights left at $ROOT/models/"
