#!/usr/bin/env bash
# On a strong (80GB-class) GPU, download Qwen2.5-14B Q4 if it is not already
# on the volume and there is enough free space. Never deletes the 7B or SDXL.
# Does not start the pod. Heartbeats a status file so idle-stop can wait.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
# shellcheck source=select-model.sh
source "$ROOT/select-model.sh"
LOGDIR="$ROOT/logs"
STATUS="$LOGDIR/strong-download.status"
LOG="$LOGDIR/ensure-strong-model.log"
M14="$ROOT/models/Qwen2.5-14B-Instruct-Q4_K_M.gguf"
URL="${NOOK_STRONG_MODEL_URL:-https://huggingface.co/bartowski/Qwen2.5-14B-Instruct-GGUF/resolve/main/Qwen2.5-14B-Instruct-Q4_K_M.gguf}"
# 14B Q4 is ~9GB; require 12GiB free so 7B + SDXL stay put.
NEED_BYTES=$((12 * 1024 * 1024 * 1024))

mkdir -p "$LOGDIR" "$ROOT/models"
exec >>"$LOG" 2>&1

heartbeat() {
  echo "downloading $(date +%s)" > "$STATUS"
}

finish() {
  echo "$1 $(date +%s)" > "$STATUS"
}

if [[ "${NOOK_GPU_TIER}" != "strong" ]]; then
  finish "skipped"
  echo "not a strong GPU (${NOOK_GPU_TIER}); skip 14B download"
  exit 0
fi
if [[ -f "$M14" ]]; then
  finish "ready"
  echo "14B already on disk"
  exit 0
fi

free="$(df -B1 --output=avail /workspace 2>/dev/null | tail -1 | tr -d ' ' || echo 0)"
if ! [[ "$free" =~ ^[0-9]+$ ]] || (( free < NEED_BYTES )); then
  finish "nospace"
  echo "not enough free space for 14B (need 12GiB, have ${free} bytes)"
  exit 0
fi

heartbeat
# Keep the status file fresh while curl runs so idle-stop can see it.
heartbeat_loop() {
  while true; do
    heartbeat
    sleep 15
  done
}
heartbeat_loop &
hb=$!
trap 'kill "$hb" 2>/dev/null || true' EXIT

echo "downloading 14B Q4_K_M into $M14.partial"
if curl -fL --retry 5 --retry-delay 3 -C - -o "$M14.partial" "$URL"; then
  mv "$M14.partial" "$M14"
  finish "ready"
  echo "14B download complete"
  # Reload llama-server so this session can use the stronger model.
  if [[ -x "$ROOT/stop.sh" && -x "$ROOT/start.sh" ]]; then
    "$ROOT/stop.sh" || true
    "$ROOT/start.sh" || echo "start.sh failed after 14B download; 7B may be down"
  fi
  exit 0
fi
finish "failed"
echo "14B download failed; keeping 7B"
exit 1
