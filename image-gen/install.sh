#!/usr/bin/env bash
# Install the still-image backend on the Runpod A40 volume.
# Run this ON the pod after it is started. Do NOT run on the Grok Bot box
# (no GPU, and this would download ~10GB of weights).
# Does not print secrets. Does not touch live Nook. Does not enable Auto-Pay.
set -euo pipefail

TRIAL="${NOOK_TRIAL_ROOT:-/workspace/nook-local-llm-trial}"
ROOT="$(cd "$(dirname "$0")" && pwd)"
LOG="$TRIAL/logs/image-install.log"
STATUS="$TRIAL/logs/image-install-status.txt"
VENV="$TRIAL/image-gen-venv"
MODELS="$TRIAL/models"
HF_HOME="$MODELS/hf-cache"
CKPT="$MODELS/animagine-xl-3.1.safetensors"
CKPT_URL="https://huggingface.co/cagliostrolab/animagine-xl-3.1/resolve/main/animagine-xl-3.1.safetensors"
# Official Animagine XL 3.1 (fp16 safetensors) is about 6.94 GiB.
IP_DIR="$HF_HOME/ip-adapter"
IP_REPO="https://huggingface.co/h94/IP-Adapter"

mkdir -p "$TRIAL/logs" "$MODELS" "$HF_HOME"
chmod 755 "$ROOT/install.sh" "$ROOT/start.sh" "$ROOT/stop.sh" "$ROOT/smoke_test.sh" 2>/dev/null || true
exec >>"$LOG" 2>&1
say() { echo "[$(date -Is)] $*"; echo "$*" > "$STATUS"; }

say "image-gen install start"
if ! command -v python3 >/dev/null; then
  say "ERROR: python3 missing"
  exit 1
fi

# Reuse the image's PyTorch — do not re-download CUDA wheels onto the 40GB volume.
if [[ ! -x "$VENV/bin/python" ]]; then
  say "creating venv with system site-packages (for image PyTorch)"
  python3 -m venv --system-site-packages "$VENV"
fi
# shellcheck disable=SC1091
source "$VENV/bin/activate"
export HF_HOME
export TRANSFORMERS_CACHE="$HF_HOME/transformers"
export HF_HUB_CACHE="$HF_HOME/hub"
export PIP_DISABLE_PIP_VERSION_CHECK=1

say "installing diffusers stack (no torch wheel)"
pip install -q --upgrade pip
pip install -q "diffusers>=0.31.0" transformers accelerate safetensors pillow protobuf sentencepiece huggingface_hub

if ! python -c "import torch; assert torch.cuda.is_available()" 2>/dev/null; then
  say "WARN: torch.cuda is not available in this venv. The Runpod PyTorch image should provide it. Continuing with downloads."
fi

download() {
  local url="$1" dest="$2"
  if [[ -f "$dest" && -s "$dest" ]]; then
    echo "already have $dest ($(du -h "$dest" | awk '{print $1}'))"
    return 0
  fi
  say "downloading $(basename "$dest")"
  curl -fL --retry 5 --retry-delay 3 -C - -o "$dest.partial" "$url"
  mv "$dest.partial" "$dest"
}

download "$CKPT_URL" "$CKPT"

# SDXL text encoders / tokenizers used by from_single_file (cached on the volume).
say "prefetching SDXL text encoders into $HF_HOME (resume-safe)"
python - <<'PY'
import os
from huggingface_hub import snapshot_download
os.environ.setdefault("HF_HOME", os.environ.get("HF_HOME", "/workspace/nook-local-llm-trial/models/hf-cache"))
snapshot_download(
    "stabilityai/stable-diffusion-xl-base-1.0",
    allow_patterns=[
        "tokenizer/*",
        "tokenizer_2/*",
        "text_encoder/*",
        "text_encoder_2/*",
        "scheduler/*",
        "model_index.json",
    ],
)
print("sdxl base encoders ready")
PY

# IP-Adapter Plus for SDXL (identity-preserving edits). Optional: skip if it fails.
say "prefetching IP-Adapter Plus SDXL"
mkdir -p "$IP_DIR"
python - <<PY
import os
from pathlib import Path
from huggingface_hub import hf_hub_download, snapshot_download
dest = Path(os.environ.get("IP_DIR", "$IP_DIR"))
dest.mkdir(parents=True, exist_ok=True)
# plus_sdxl_vit-h needs models/image_encoder (CLIP ViT-H, hidden 1280).
# Do NOT download sdxl_models/image_encoder (OpenCLIP ViT-bigG, hidden 1664)
# or the duplicate pytorch_model.bin — those waste space and break generation.
try:
    from huggingface_hub import hf_hub_download
    weight = hf_hub_download(
        "h94/IP-Adapter",
        filename="sdxl_models/ip-adapter-plus_sdxl_vit-h.bin",
    )
    enc_cfg = hf_hub_download(
        "h94/IP-Adapter",
        filename="models/image_encoder/config.json",
    )
    enc_w = hf_hub_download(
        "h94/IP-Adapter",
        filename="models/image_encoder/model.safetensors",
    )
    enc_dir = Path(enc_cfg).parent
    dest_w = dest / "ip-adapter-plus_sdxl_vit-h.bin"
    dest_e = dest / "image_encoder"
    if not dest_w.exists():
        dest_w.symlink_to(weight)
    if dest_e.is_symlink() or dest_e.exists():
        if dest_e.is_symlink() or dest_e.is_file():
            dest_e.unlink()
        # if it is a real directory with the wrong encoder, replace the link
        elif dest_e.is_dir():
            # leave a real dir alone only when it is already ViT-H
            pass
    if not dest_e.exists():
        dest_e.symlink_to(enc_dir)
    print("ip-adapter weight:", weight)
    print("ip-adapter encoder:", enc_dir)
except Exception as e:
    print("WARN: ip-adapter download failed:", type(e).__name__, e)
PY

# Record disk use so the operator can confirm the 40GB volume still has slack.
say "disk after image-gen install"
df -h "$TRIAL" || df -h /workspace || true
du -sh "$CKPT" "$HF_HOME" "$VENV" 2>/dev/null || true
say "image-gen install complete"
echo "ok $(date -Is)" > "$TRIAL/logs/image-install-ok"
