#!/usr/bin/env bash
# Start the loopback SDXL backend on 127.0.0.1:9933. Does not start the pod.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
TRIAL="${NOOK_TRIAL_ROOT:-/workspace/nook-local-llm-trial}"
VENV="${NOOK_IMAGE_VENV:-$TRIAL/image-gen-venv}"
PIDFILE="$TRIAL/logs/image-backend.pid"
LOG="$TRIAL/logs/image-backend.log"
HOST="${NOOK_IMAGE_HOST:-127.0.0.1}"
PORT="${NOOK_IMAGE_PORT:-9933}"
MODEL="${NOOK_SDXL_MODEL:-$TRIAL/models/animagine-xl-3.1.safetensors}"

case "$HOST" in
  127.0.0.1|localhost|::1) ;;
  *) echo "Refusing to bind non-loopback image backend: $HOST" >&2; exit 2 ;;
esac

mkdir -p "$TRIAL/logs"
# Pidfiles live on the volume and survive pod stops. A new container reuses
# low PIDs, so kill -0 on a stale number can hit an unrelated process and
# skip starting SDXL (images then fail with connection refused).
already=0
if [[ -f "$PIDFILE" ]]; then
  oldpid="$(cat "$PIDFILE" 2>/dev/null || true)"
  if [[ -n "${oldpid}" ]] && kill -0 "${oldpid}" 2>/dev/null; then
    oldcmd="$(tr '\0' ' ' < "/proc/${oldpid}/cmdline" 2>/dev/null || true)"
    if [[ "${oldcmd}" == *sdxl_server.py* ]] && curl -sf --max-time 1 "http://${HOST}:${PORT}/health" >/dev/null 2>&1; then
      already=1
    fi
  fi
  if [[ "${already}" -ne 1 ]]; then
    rm -f "$PIDFILE"
  fi
fi
if [[ "${already}" -eq 1 ]]; then
  echo "Image backend already running (pid $(cat "$PIDFILE"))"
  exit 0
fi
if [[ ! -f "$MODEL" ]]; then
  echo "Checkpoint not installed: $MODEL" >&2
  echo "Run $ROOT/install.sh on the A40 volume first." >&2
  exit 1
fi
PYTHON="$VENV/bin/python"
if [[ ! -x "$PYTHON" ]]; then
  PYTHON="$(command -v python3)"
fi

export NOOK_TRIAL_ROOT="$TRIAL"
export NOOK_SDXL_MODEL="$MODEL"
export NOOK_IMAGE_HOST="$HOST"
export NOOK_IMAGE_PORT="$PORT"
export NOOK_IMAGE_LOG="$LOG"
# The Runpod image pre-sets HF_HOME=/workspace/.cache/huggingface; always use
# the volume cache that image-gen/install.sh populated, otherwise IP-Adapter
# and the SDXL encoders are missed (or re-downloaded onto the 40GB volume).
export HF_HOME="$TRIAL/models/hf-cache"
export TRANSFORMERS_CACHE="$HF_HOME/transformers"
export HF_HUB_CACHE="$HF_HOME/hub"
export NOOK_IP_ADAPTER_DIR="$HF_HOME/ip-adapter"
export TZ="Asia/Hong_Kong"

setsid nohup "$PYTHON" "$ROOT/sdxl_server.py" >> "$LOG" 2>&1 < /dev/null &
echo $! > "$PIDFILE"

ok=0
for _ in $(seq 1 40); do
  if curl -sf --max-time 1 "http://${HOST}:${PORT}/health" >/dev/null 2>&1; then
    ok=1
    break
  fi
  sleep 0.25
done
if [[ "$ok" -ne 1 ]]; then
  echo "Image backend failed to start. See $LOG" >&2
  exit 1
fi
echo "Image backend started (pid $(cat "$PIDFILE")) on ${HOST}:${PORT} (model may still be loading)"
