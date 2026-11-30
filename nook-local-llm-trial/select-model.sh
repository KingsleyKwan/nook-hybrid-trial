#!/usr/bin/env bash
# Pick a local GGUF for the current GPU class. Does not download or delete models.
# Safe to source from start.sh or run standalone.
set -euo pipefail
_SELF="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="${NOOK_TRIAL_ROOT:-${ROOT:-$_SELF}}"
MODELS="$ROOT/models"
LOGDIR="$ROOT/logs"
mkdir -p "$LOGDIR" "$MODELS"

M7="$MODELS/Qwen2.5-7B-Instruct-Q4_K_M.gguf"
M14="$MODELS/Qwen2.5-14B-Instruct-Q4_K_M.gguf"
M32="$MODELS/Qwen2.5-32B-Instruct-Q4_K_M.gguf"

GPU_NAME="${NOOK_GPU_NAME:-}"
GPU_MB="${NOOK_GPU_MEMORY_MB:-}"
if [[ -z "$GPU_NAME" || -z "$GPU_MB" ]] && command -v nvidia-smi >/dev/null 2>&1; then
  GPU_NAME="$(nvidia-smi --query-gpu=name --format=csv,noheader 2>/dev/null | head -1 | sed 's/^[[:space:]]*//;s/[[:space:]]*$//')"
  GPU_MB="$(nvidia-smi --query-gpu=memory.total --format=csv,noheader,nounits 2>/dev/null | head -1 | tr -d ' ')"
fi
GPU_NAME="${GPU_NAME:-unknown}"
GPU_MB="${GPU_MB:-0}"

tier_from_gpu() {
  local name_l mem
  name_l="$(echo "$GPU_NAME" | tr '[:upper:]' '[:lower:]')"
  mem="${GPU_MB:-0}"
  if [[ "$mem" =~ ^[0-9]+$ ]] && (( mem >= 70000 )); then
    echo strong
    return
  fi
  if [[ "$name_l" == *h100* || "$name_l" == *a100* || "$name_l" == *h200* ]]; then
    echo strong
    return
  fi
  if [[ "$mem" =~ ^[0-9]+$ ]] && (( mem >= 40000 )); then
    echo standard
    return
  fi
  case "$name_l" in
    *a40*|*l40*|*a6000*|*6000*ada*|*pro*5000*)
      echo standard
      return
      ;;
  esac
  echo budget
}

NOOK_GPU_TIER="${NOOK_GPU_TIER:-$(tier_from_gpu)}"

pick_model() {
  if [[ "${NOOK_GPU_TIER}" == "strong" ]]; then
    if [[ -f "$M32" ]]; then
      echo "$M32|qwen2.5-32b-instruct-q4_k_m"
      return
    fi
    if [[ -f "$M14" ]]; then
      echo "$M14|qwen2.5-14b-instruct-q4_k_m"
      return
    fi
  fi
  echo "$M7|qwen2.5-7b-instruct-q4_k_m"
}

picked="$(pick_model)"
NOOK_LLM_MODEL="${NOOK_LLM_MODEL:-${picked%%|*}}"
NOOK_LLM_ALIAS="${NOOK_LLM_ALIAS:-${picked##*|}}"

export NOOK_GPU_NAME="$GPU_NAME" NOOK_GPU_MEMORY_MB="$GPU_MB" NOOK_GPU_TIER NOOK_LLM_MODEL NOOK_LLM_ALIAS

# Write a small status file the UI / Worker can read. No secrets.
python3 - "$LOGDIR/gpu-tier.json" <<'PY' || true
import json, os, sys
path = sys.argv[1]
data = {
    "tier": os.environ.get("NOOK_GPU_TIER") or "",
    "gpuName": os.environ.get("NOOK_GPU_NAME") or "",
    "memoryMb": os.environ.get("NOOK_GPU_MEMORY_MB") or "",
    "model": os.environ.get("NOOK_LLM_MODEL") or "",
    "alias": os.environ.get("NOOK_LLM_ALIAS") or "",
}
with open(path, "w", encoding="utf-8") as f:
    json.dump(data, f, ensure_ascii=False)
    f.write("\n")
PY

echo "GPU tier=${NOOK_GPU_TIER} name=${NOOK_GPU_NAME} mem=${GPU_MB}MiB model=$(basename -- "$NOOK_LLM_MODEL")"
