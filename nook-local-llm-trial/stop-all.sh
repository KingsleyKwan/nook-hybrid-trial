#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
IMAGE_GEN="$ROOT/image-gen"
if [[ ! -x "$IMAGE_GEN/stop.sh" ]]; then
  IMAGE_GEN="/workspace/nook-runpod-bootstrap/image-gen"
fi
if [[ -x "$IMAGE_GEN/stop.sh" ]]; then
  "$IMAGE_GEN/stop.sh" || true
fi
if [[ -x "$ROOT/hybrid-ui/stop.sh" ]]; then
  "$ROOT/hybrid-ui/stop.sh" || true
fi
"$ROOT/stop.sh" || true
echo "Stopped."
