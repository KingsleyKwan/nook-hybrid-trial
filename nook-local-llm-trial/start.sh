#!/usr/bin/env bash
# Start Qwen2.5-7B-Instruct on the local loopback, offloaded to the GPU.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
# shellcheck source=select-model.sh
if [[ -f "$ROOT/select-model.sh" ]]; then
  # shellcheck disable=SC1091
  source "$ROOT/select-model.sh"
fi
BIN="${NOOK_LLAMA_BIN:-$ROOT/runtime/llama-cuda/llama-server}"
if [[ ! -x "$BIN" ]]; then
  # Common layouts from official llama.cpp Ubuntu CUDA tarballs
  for c in \
    "$ROOT/runtime/llama-cuda/llama-server" \
    "$ROOT/runtime/llama-cuda/bin/llama-server" \
    "$ROOT/runtime/llama-server"
  do
    if [[ -x "$c" ]]; then BIN="$c"; break; fi
  done
fi
# Official Ubuntu CUDA tarball layout: runtime/llama-cuda/llama-bXXXX/llama-server
if [[ ! -x "$BIN" ]]; then
  shopt -s nullglob
  for c in "$ROOT"/runtime/llama-cuda/llama-b*/llama-server "$ROOT"/runtime/llama-cuda/*/llama-server; do
    if [[ -x "$c" ]]; then BIN="$c"; break; fi
  done
  shopt -u nullglob
fi
MODEL="${NOOK_LLM_MODEL:-$ROOT/models/Qwen2.5-7B-Instruct-Q4_K_M.gguf}"
PIDFILE="$ROOT/logs/llama-server.pid"
LOG="$ROOT/logs/llama-server.log"
HOST="${NOOK_LLM_HOST:-127.0.0.1}"
PORT="${NOOK_LLM_PORT:-9931}"
NGL="${NOOK_LLM_NGL:-999}"
CTX="${NOOK_LLM_CTX:-8192}"

if [[ ! -x "$BIN" ]]; then
  echo "Missing llama-server binary (looked under $ROOT/runtime/)." >&2
  exit 1
fi
if [[ ! -f "$MODEL" ]]; then
  echo "Missing model: $MODEL" >&2
  exit 1
fi
if [[ -f "$PIDFILE" ]] && kill -0 "$(cat "$PIDFILE")" 2>/dev/null; then
  echo "Already running (pid $(cat "$PIDFILE")) on ${HOST}:${PORT}"
  exit 0
fi

mkdir -p "$ROOT/logs"
cd "$(dirname "$BIN")"
# Keep llama-server on loopback only. The public proxy talks to the PIN-gated UI.
nohup ./$(basename "$BIN") \
  -m "$MODEL" \
  --host "$HOST" \
  --port "$PORT" \
  -c "$CTX" \
  -t 8 \
  -tb 8 \
  -ngl "$NGL" \
  -np 1 \
  -ctk q8_0 \
  -ctv q8_0 \
  -b 512 \
  -ub 256 \
  --jinja \
  --alias "${NOOK_LLM_ALIAS:-qwen2.5-7b-instruct-q4_k_m}" \
  >> "$LOG" 2>&1 &
echo $! > "$PIDFILE"
echo "Started llama-server pid $(cat "$PIDFILE")  ${HOST}:${PORT}  ngl=${NGL}"
echo "Log: $LOG"
