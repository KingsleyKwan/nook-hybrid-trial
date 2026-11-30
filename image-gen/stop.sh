#!/usr/bin/env bash
# Stop the loopback image backend. Does not stop the pod or delete weights.
set -euo pipefail
TRIAL="${NOOK_TRIAL_ROOT:-/workspace/nook-local-llm-trial}"
PIDFILE="$TRIAL/logs/image-backend.pid"
if [[ ! -f "$PIDFILE" ]]; then
  echo "Image backend is not running."
  exit 0
fi
pid="$(cat "$PIDFILE")"
if kill -0 "$pid" 2>/dev/null; then
  kill "$pid" 2>/dev/null || true
  for _ in $(seq 1 20); do
    kill -0 "$pid" 2>/dev/null || break
    sleep 0.2
  done
  if kill -0 "$pid" 2>/dev/null; then
    kill -9 "$pid" 2>/dev/null || true
  fi
fi
rm -f "$PIDFILE"
echo "Image backend stopped."
