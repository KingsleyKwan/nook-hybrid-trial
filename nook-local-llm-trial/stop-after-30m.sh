#!/usr/bin/env bash
# Optional: stop this pod after 30 minutes. Official pattern uses runpodctl.
# Not enabled by default. Usage: nohup /workspace/nook-local-llm-trial/stop-after-30m.sh &
set -euo pipefail
sleep 30m
if command -v runpodctl >/dev/null 2>&1 && [[ -n "${RUNPOD_POD_ID:-}" ]]; then
  runpodctl pod stop "$RUNPOD_POD_ID" || true
fi
