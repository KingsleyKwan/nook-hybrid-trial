#!/usr/bin/env bash
# Start the hybrid chat UI on 0.0.0.0:9932 with the PIN gate required.
# Does not start llama-server. Does not touch live Nook.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
export NOOK_HYBRID_UI_HOST="${NOOK_HYBRID_UI_HOST:-0.0.0.0}"
export NOOK_HYBRID_UI_PORT="${NOOK_HYBRID_UI_PORT:-9932}"
export NOOK_HYBRID_UI_ALLOW_PUBLIC=1
export NOOK_HYBRID_UI_REQUIRE_PIN=1
export NOOK_HYBRID_SECRET_DIR="${NOOK_HYBRID_SECRET_DIR:-/workspace/nook-local-llm-trial/secrets}"
export TZ="Asia/Hong_Kong"
# Persist Grok CLI auth + binary on the network volume across pod stops.
export HOME_GROK="${HOME_GROK:-/workspace/nook-local-llm-trial/secrets/grok-home}"
if [[ -x "$HOME_GROK/.grok/bin/grok" ]]; then
  export GROK_BIN="${GROK_BIN:-$HOME_GROK/.grok/bin/grok}"
elif [[ -x "$HOME_GROK/bin/grok" ]]; then
  export GROK_BIN="${GROK_BIN:-$HOME_GROK/bin/grok}"
fi
if [[ -n "${GROK_BIN:-}" ]]; then
  export PATH="$(dirname "$GROK_BIN"):${PATH:-/usr/bin}"
fi
if [[ -d "$HOME_GROK/.grok" ]]; then
  if [[ ! -e "$HOME/.grok" && ! -L "$HOME/.grok" ]]; then
    ln -sfn "$HOME_GROK/.grok" "$HOME/.grok"
  elif [[ -L "$HOME/.grok" ]]; then
    ln -sfn "$HOME_GROK/.grok" "$HOME/.grok"
  fi
fi

HOST="$NOOK_HYBRID_UI_HOST"
PORT="$NOOK_HYBRID_UI_PORT"
PIDFILE="$ROOT/logs/hybrid-ui.pid"
LOG="$ROOT/logs/hybrid-ui.log"
PROBE="127.0.0.1"

mkdir -p "$ROOT/logs" "$NOOK_HYBRID_SECRET_DIR"
chmod 700 "$NOOK_HYBRID_SECRET_DIR" || true

if [[ -f "$PIDFILE" ]] && kill -0 "$(cat "$PIDFILE")" 2>/dev/null; then
  echo "Already running (pid $(cat "$PIDFILE")) on http://${HOST}:${PORT}/"
  exit 0
fi

cd "$ROOT"
setsid nohup python3 "$ROOT/server.py" >> "$LOG" 2>&1 < /dev/null &
echo $! > "$PIDFILE"

ok=0
for _ in $(seq 1 40); do
  if curl -sf --max-time 1 "http://${PROBE}:${PORT}/api/status" >/dev/null 2>&1; then
    ok=1
    break
  fi
  sleep 0.15
done
if [[ "$ok" -ne 1 ]]; then
  echo "UI failed to start. See $LOG" >&2
  exit 1
fi

echo "Hybrid UI started (pid $(cat "$PIDFILE")) on ${HOST}:${PORT}"
echo "Public access is PIN-gated. llama-server starts only on fallback."
