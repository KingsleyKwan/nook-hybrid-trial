#!/usr/bin/env bash
# Start the localhost-only hybrid chat UI. Does not start llama-server.
# Does not touch live Nook and does not publish anything.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
HOST="${NOOK_HYBRID_UI_HOST:-127.0.0.1}"
PORT="${NOOK_HYBRID_UI_PORT:-9932}"
PIDFILE="$ROOT/logs/hybrid-ui.pid"
LOG="$ROOT/logs/hybrid-ui.log"

case "$HOST" in
  127.0.0.1|localhost|::1) ;;
  *)
    echo "Refusing to bind non-loopback host: $HOST" >&2
    exit 2
    ;;
esac

mkdir -p "$ROOT/logs" "$HOME/.local/bin"

# Grok CLI lives at ~/.grok/bin/grok; keep a stable path for the hybrid pipeline.
if [ ! -x "$HOME/.local/bin/grok" ] && [ -x "$HOME/.grok/bin/grok" ]; then
  ln -sfn "$HOME/.grok/bin/grok" "$HOME/.local/bin/grok"
fi
export PATH="$HOME/.local/bin:$HOME/.grok/bin:${PATH:-/usr/bin}"


if [[ -f "$PIDFILE" ]] && kill -0 "$(cat "$PIDFILE")" 2>/dev/null; then
  echo "Already running (pid $(cat "$PIDFILE")) on http://${HOST}:${PORT}/"
  exit 0
fi

# If the port is taken by a stale process we don't own, refuse rather than rebind widely.
if command -v ss >/dev/null 2>&1; then
  if ss -lptn | grep -q "127.0.0.1:${PORT}"; then
    echo "Port ${HOST}:${PORT} already in use." >&2
    exit 1
  fi
fi

cd "$ROOT"
nohup python3 "$ROOT/server.py" >> "$LOG" 2>&1 &
echo $! > "$PIDFILE"

# Wait until the server answers or fail.
ok=0
for _ in $(seq 1 40); do
  if curl -sf --max-time 1 "http://${HOST}:${PORT}/api/status" >/dev/null 2>&1; then
    ok=1
    break
  fi
  sleep 0.15
done
if [[ "$ok" -ne 1 ]]; then
  echo "UI failed to start. See $LOG" >&2
  exit 1
fi

echo "Hybrid UI started (pid $(cat "$PIDFILE"))"
echo "Open on this box / Grok Bot desktop: http://${HOST}:${PORT}/"
echo "Live Nook is untouched. llama-server is not started until a fallback is needed."
