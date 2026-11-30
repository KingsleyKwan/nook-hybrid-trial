#!/usr/bin/env bash
# Idempotent first-boot install for the Nook hybrid trial on a Runpod GPU pod.
# Downloads CUDA llama.cpp + Qwen2.5-7B Q4_K_M, then starts the services.
# Does not touch live Nook. Does not print secrets.
set -euo pipefail
ROOT="/workspace/nook-local-llm-trial"
LOG="$ROOT/logs/install.log"
STATUS="$ROOT/logs/install-status.txt"
LLAMA_TAG="${LLAMA_TAG:-b12445}"
LLAMA_URL="https://github.com/ggml-org/llama.cpp/releases/download/${LLAMA_TAG}/llama-${LLAMA_TAG}-bin-ubuntu-cuda-12.8-x64.tar.gz"
MODEL_URL="https://huggingface.co/bartowski/Qwen2.5-7B-Instruct-GGUF/resolve/main/Qwen2.5-7B-Instruct-Q4_K_M.gguf"
MODEL="$ROOT/models/Qwen2.5-7B-Instruct-Q4_K_M.gguf"

mkdir -p "$ROOT/logs" "$ROOT/models" "$ROOT/runtime" "$ROOT/secrets"
chmod 700 "$ROOT/secrets" || true
chmod 755 "$ROOT/install.sh" "$ROOT/start.sh" "$ROOT/stop.sh" "$ROOT/hybrid-ui/start-runpod.sh" "$ROOT/start-all.sh" "$ROOT/stop-all.sh" 2>/dev/null || true

exec >>"$LOG" 2>&1
say() { echo "[$(date -Is)] $*"; echo "$*" > "$STATUS"; }
say "install start"

# --- llama.cpp CUDA 12.8 prebuilt (matches runpod/pytorch cu128 image) ---
find_llama() {
  for c in \
    "$ROOT/runtime/llama-cuda/llama-server" \
    "$ROOT/runtime/llama-cuda/bin/llama-server" \
    "$ROOT/runtime/llama-server"
  do
    [[ -x "$c" ]] && { echo "$c"; return 0; }
  done
  # Search one level down after extract
  local found
  found="$(find "$ROOT/runtime/llama-cuda" -maxdepth 3 -type f -name llama-server -perm -111 2>/dev/null | head -1 || true)"
  if [[ -n "$found" ]]; then echo "$found"; return 0; fi
  return 1
}

if ! find_llama >/dev/null; then
  say "downloading llama.cpp ${LLAMA_TAG} CUDA 12.8"
  tmp="$ROOT/runtime/llama-${LLAMA_TAG}-cuda128.tgz"
  curl -fL --retry 5 --retry-delay 3 -C - -o "$tmp" "$LLAMA_URL"
  mkdir -p "$ROOT/runtime/llama-cuda"
  tar -xzf "$tmp" -C "$ROOT/runtime/llama-cuda" --strip-components=0
  # If the tarball has a single top folder, that's fine; find_llama searches it.
  if ! find_llama >/dev/null; then
    say "ERROR: llama-server not found after extract"
    find "$ROOT/runtime/llama-cuda" -maxdepth 3 -type f | head -50 >>"$LOG" || true
    exit 1
  fi
  rm -f "$tmp"
fi
export NOOK_LLAMA_BIN="$(find_llama)"
say "llama-server at $NOOK_LLAMA_BIN"

# --- model ---
if [[ ! -f "$MODEL" ]]; then
  say "downloading Qwen2.5-7B-Instruct Q4_K_M (~4.7GB)"
  curl -fL --retry 5 --retry-delay 3 -C - -o "$MODEL.partial" "$MODEL_URL"
  mv "$MODEL.partial" "$MODEL"
fi
say "model ready $(du -h "$MODEL" | awk '{print $1}')"

# --- start services ---
say "starting llama-server"
"$ROOT/start.sh"
# Wait for health so the first fallback is not a 3-minute cold start surprise
ok=0
for _ in $(seq 1 120); do
  if curl -sf --max-time 1 "http://127.0.0.1:9931/health" >/dev/null 2>&1; then
    ok=1
    break
  fi
  sleep 1
done
if [[ "$ok" -ne 1 ]]; then
  say "ERROR: llama-server did not become healthy. See $ROOT/logs/llama-server.log"
  tail -n 80 "$ROOT/logs/llama-server.log" || true
  exit 1
fi

say "starting hybrid UI"
"$ROOT/hybrid-ui/start-runpod.sh"

say "install complete"
echo "ok $(date -Is)" > "$ROOT/logs/install-ok"
