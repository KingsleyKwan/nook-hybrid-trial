#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
"$ROOT/start.sh"
"$ROOT/hybrid-ui/start-runpod.sh"
# Image backend is optional until image-gen/install.sh has been run on the volume.
IMAGE_GEN="$ROOT/image-gen"
if [[ ! -x "$IMAGE_GEN/start.sh" ]]; then
  IMAGE_GEN="/workspace/nook-runpod-bootstrap/image-gen"
fi
if [[ -x "$IMAGE_GEN/start.sh" && -f "${NOOK_SDXL_MODEL:-$ROOT/models/animagine-xl-3.1.safetensors}" ]]; then
  "$IMAGE_GEN/start.sh" || echo "Image backend did not start (UI will show a graceful 尚未安裝 / 載入中)."
else
  echo "Image backend not installed yet; 呢個場面 will fail gracefully until image-gen/install.sh is run."
fi
# On a strong GPU, fetch 14B in the background if disk allows (resumable).
# Idle-stop will hold while logs/strong-download.status is fresh.
if [[ -x "$ROOT/ensure-strong-model.sh" ]]; then
  nohup "$ROOT/ensure-strong-model.sh" >/dev/null 2>&1 &
fi
echo "Nook hybrid trial is up on 0.0.0.0:9932 (PIN required)."
