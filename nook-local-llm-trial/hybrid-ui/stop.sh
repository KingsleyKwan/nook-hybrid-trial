#!/usr/bin/env bash
# Stop the hybrid chat UI and release llama-server RAM if it is running.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
PIDFILE="$ROOT/logs/hybrid-ui.pid"
TRIAL_STOP="$(cd "$ROOT/.." && pwd)/stop.sh"

stop_pid() {
  local pid="$1"
  if ! kill -0 "$pid" 2>/dev/null; then
    return 0
  fi
  kill "$pid" 2>/dev/null || true
  for _ in $(seq 1 30); do
    if ! kill -0 "$pid" 2>/dev/null; then
      echo "Stopped UI pid $pid"
      return 0
    fi
    sleep 0.2
  done
  echo "PID $pid still running, sending SIGKILL"
  kill -9 "$pid" 2>/dev/null || true
}


TUNNEL_STOP="$ROOT/stop-tunnel.sh"
if [[ -x "$TUNNEL_STOP" ]]; then
  "$TUNNEL_STOP" || true
fi

if [[ -f "$PIDFILE" ]]; then
  PID="$(cat "$PIDFILE")"
  stop_pid "$PID"
  rm -f "$PIDFILE"
else
  echo "No UI pidfile."
fi

# Always try to stop llama-server so an idle 8 GiB model is not left behind
# if the UI process could not run its own cleanup.
if [[ -x "$TRIAL_STOP" ]]; then
  "$TRIAL_STOP" || true
fi

echo "Hybrid UI stopped. Live Nook was not touched."
