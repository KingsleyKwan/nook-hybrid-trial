#!/usr/bin/env python3
"""Local SDXL still-image backend for the Nook hybrid trial.

Binds 127.0.0.1 only. Used by hybrid-ui/image_gen.py.
  GET  /health
  POST /generate  JSON → writes JPEGs under out_dir and returns paths.

Modes:
  txt2img    — identity candidate portraits / sheets (no anchor yet)
  img2img    — image-edit against the chosen portrait or FRONT+3/4 sheet
  ipadapter  — preferred identity-preserving edit; falls back to img2img

Does not print secrets. Does not touch live Nook.
"""
from __future__ import annotations

import json
import os
import sys
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HOST = os.environ.get("NOOK_IMAGE_HOST", "127.0.0.1")
PORT = int(os.environ.get("NOOK_IMAGE_PORT", "9933"))
TRIAL_ROOT = Path(os.environ.get("NOOK_TRIAL_ROOT", "/workspace/nook-local-llm-trial"))
MODEL_PATH = Path(
    os.environ.get(
        "NOOK_SDXL_MODEL",
        str(TRIAL_ROOT / "models" / "animagine-xl-3.1.safetensors"),
    )
)
HF_HOME = Path(os.environ.get("HF_HOME", str(TRIAL_ROOT / "models" / "hf-cache")))
IP_ADAPTER_DIR = Path(os.environ.get("NOOK_IP_ADAPTER_DIR", str(HF_HOME / "ip-adapter")))
LOG = Path(os.environ.get("NOOK_IMAGE_LOG", str(TRIAL_ROOT / "logs" / "image-backend.log")))

STATE = {
    "ready": False,
    "loading": False,
    "error": None,
    "pipe": None,
    "img_pipe": None,
    "has_ip": False,
    "device": "cpu",
}
LOAD_LOCK = threading.Lock()
GEN_LOCK = threading.Lock()


def log(msg: str) -> None:
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}\n"
    sys.stderr.write(line)
    sys.stderr.flush()
    try:
        LOG.parent.mkdir(parents=True, exist_ok=True)
        with LOG.open("a", encoding="utf-8") as fh:
            fh.write(line)
    except OSError:
        pass


def health() -> dict:
    modes = ["txt2img"]
    if STATE["ready"]:
        modes.append("img2img")
        if STATE["has_ip"]:
            modes.append("ipadapter")
    return {
        "ok": True,
        "ready": bool(STATE["ready"]),
        "loading": bool(STATE["loading"]),
        "model": "Animagine XL 3.1" if MODEL_PATH.exists() else None,
        "model_path": str(MODEL_PATH) if MODEL_PATH.exists() else None,
        "modes": modes,
        "has_ip_adapter": bool(STATE["has_ip"]),
        "device": STATE["device"],
        "detail": (
            "ready"
            if STATE["ready"]
            else ("loading" if STATE["loading"] else (STATE["error"] or "not_loaded"))
        ),
    }


def _pick_device():
    try:
        import torch

        if torch.cuda.is_available():
            return "cuda", torch.float16
        return "cpu", torch.float32
    except Exception:
        return "cpu", None


def load_pipeline() -> None:
    with LOAD_LOCK:
        if STATE["ready"] or STATE["loading"]:
            return
        STATE["loading"] = True
        STATE["error"] = None
    try:
        if not MODEL_PATH.is_file():
            raise FileNotFoundError(f"checkpoint missing: {MODEL_PATH}")
        os.environ.setdefault("HF_HOME", str(HF_HOME))
        os.environ.setdefault("TRANSFORMERS_CACHE", str(HF_HOME / "transformers"))
        os.environ.setdefault("HF_HUB_CACHE", str(HF_HOME / "hub"))
        device, dtype = _pick_device()
        if dtype is None:
            raise RuntimeError("PyTorch is not installed")
        import torch
        from diffusers import (
            EulerAncestralDiscreteScheduler,
            StableDiffusionXLImg2ImgPipeline,
            StableDiffusionXLPipeline,
        )

        log(f"loading {MODEL_PATH} on {device}")
        pipe = StableDiffusionXLPipeline.from_single_file(
            str(MODEL_PATH),
            torch_dtype=dtype,
            use_safetensors=True,
        )
        pipe.scheduler = EulerAncestralDiscreteScheduler.from_config(pipe.scheduler.config)
        pipe.to(device)
        # Safety checker is disabled: this is a private adult trial with its
        # own NSFW / minor gate in image_gen.py. Do not log prompts.
        if hasattr(pipe, "safety_checker"):
            pipe.safety_checker = None
        img_pipe = StableDiffusionXLImg2ImgPipeline(
            vae=pipe.vae,
            text_encoder=pipe.text_encoder,
            text_encoder_2=pipe.text_encoder_2,
            tokenizer=pipe.tokenizer,
            tokenizer_2=pipe.tokenizer_2,
            unet=pipe.unet,
            scheduler=pipe.scheduler,
        )
        img_pipe.to(device)
        if hasattr(img_pipe, "safety_checker"):
            img_pipe.safety_checker = None
        has_ip = _maybe_load_ip(pipe, device, dtype)
        STATE["pipe"] = pipe
        STATE["img_pipe"] = img_pipe
        STATE["has_ip"] = has_ip
        STATE["device"] = device
        STATE["ready"] = True
        log(f"ready (ip-adapter={'yes' if has_ip else 'no, img2img fallback'})")
    except Exception as exc:
        STATE["error"] = f"{type(exc).__name__}: {exc}"
        log(f"load failed: {STATE['error']}")
        traceback.print_exc()
    finally:
        STATE["loading"] = False


def _encoder_hidden_size(encoder_dir: Path) -> int | None:
    cfg = encoder_dir / "config.json"
    if not cfg.is_file():
        return None
    try:
        return int(json.loads(cfg.read_text()).get("hidden_size") or 0) or None
    except Exception:
        return None


def _find_vit_h_encoder() -> Path | None:
    """ip-adapter-plus_sdxl_vit-h needs CLIP ViT-H (hidden 1280).

    The official h94/IP-Adapter *sdxl_models/image_encoder* is OpenCLIP
    ViT-bigG (hidden 1664) and will crash with a matmul mismatch.
    Use models/image_encoder instead.
    """
    wanted = 1280
    candidates: list[Path] = [
        IP_ADAPTER_DIR / "image_encoder",
        IP_ADAPTER_DIR / "models" / "image_encoder",
    ]
    candidates.extend(p.parent for p in HF_HOME.glob("**/models/image_encoder/config.json"))
    seen: set[Path] = set()
    for path in candidates:
        try:
            real = path.resolve() if path.exists() else path
        except OSError:
            real = path
        if real in seen:
            continue
        seen.add(real)
        if _encoder_hidden_size(real) != wanted:
            continue
        if (real / "model.safetensors").is_file() or (real / "pytorch_model.bin").is_file():
            return real
    return None


def _maybe_load_ip(pipe, device, dtype) -> bool:
    """Attach IP-Adapter Plus if the ViT-H weights were installed; otherwise skip."""
    try:
        weight = IP_ADAPTER_DIR / "ip-adapter-plus_sdxl_vit-h.bin"
        if not weight.is_file():
            alt = list(HF_HOME.glob("**/ip-adapter-plus_sdxl_vit-h.bin"))
            if not alt:
                log("ip-adapter weights not found; will use img2img fallback")
                return False
            weight = alt[0]
        encoder = _find_vit_h_encoder()
        if encoder is None:
            log("ip-adapter skipped: CLIP ViT-H image encoder (hidden 1280) not installed; will use img2img fallback")
            return False
        kwargs = {
            "subfolder": "",
            "weight_name": weight.name,
            "image_encoder_folder": str(encoder),
        }
        pipe.load_ip_adapter(str(weight.parent), **kwargs)
        if hasattr(pipe, "set_ip_adapter_scale"):
            pipe.set_ip_adapter_scale(0.65)
        log(f"ip-adapter loaded from {weight} encoder={encoder} hidden=1280")
        return True
    except Exception as exc:
        log(f"ip-adapter skipped: {type(exc).__name__}: {exc}")
        return False


def _save_jpegs(images, out_dir: Path) -> list[str]:
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = []
    for i, im in enumerate(images):
        path = out_dir / f"{i:03d}.jpg"
        im.convert("RGB").save(path, format="JPEG", quality=90, optimize=True)
        paths.append(str(path))
    return paths


def _fit_cover(im, width: int, height: int):
    """Center-crop to the target aspect, then resize. Avoids stretching."""
    from PIL import Image
    tw, th = width, height
    if im.size == (tw, th):
        return im
    src_w, src_h = im.size
    if src_w <= 0 or src_h <= 0:
        return im.resize((tw, th), Image.Resampling.LANCZOS)
    src_ratio = src_w / src_h
    dst_ratio = tw / th
    if src_ratio > dst_ratio:
        new_w = int(src_h * dst_ratio)
        left = max(0, (src_w - new_w) // 2)
        im = im.crop((left, 0, left + new_w, src_h))
    elif src_ratio < dst_ratio:
        new_h = int(src_w / dst_ratio)
        top = max(0, (src_h - new_h) // 2)
        im = im.crop((0, top, src_w, top + new_h))
    return im.resize((tw, th), Image.Resampling.LANCZOS)


def generate(body: dict) -> dict:
    if not STATE["ready"] or STATE["pipe"] is None:
        if not STATE["loading"]:
            threading.Thread(target=load_pipeline, daemon=True).start()
        return {"ok": False, "error": "model is not ready", "status": "loading" if STATE["loading"] else "unavailable"}
    prompt = body.get("prompt") or ""
    negative = body.get("negative") or ""
    width = int(body.get("width") or 832)
    height = int(body.get("height") or 1216)
    steps = int(body.get("steps") or 28)
    cfg = float(body.get("cfg") or 6.0)
    n_images = max(1, min(4, int(body.get("n_images") or 1)))
    mode = (body.get("mode") or "txt2img").lower()
    denoise = float(body.get("denoise") or 0.55)
    out_dir = Path(body.get("out_dir") or "/tmp/nook-image-out")
    init_path = body.get("init_image")
    seeds_in = body.get("seeds") or ([body["seed"]] if body.get("seed") is not None else None)

    import torch

    generator_seeds = []
    gens = []
    if seeds_in:
        for s in list(seeds_in)[:n_images]:
            generator_seeds.append(int(s))
            gens.append(torch.Generator(device=STATE["device"]).manual_seed(int(s)))
        n_images = len(gens)
    else:
        for _ in range(n_images):
            s = int(torch.randint(0, 2**31 - 1, (1,)).item())
            generator_seeds.append(s)
            gens.append(torch.Generator(device=STATE["device"]).manual_seed(s))

    with GEN_LOCK:
        used = "txt2img"
        images = []
        from PIL import Image

        init = None
        init_raw = None
        if mode in {"ipadapter", "img2img"} and init_path and Path(init_path).is_file():
            init_raw = Image.open(init_path).convert("RGB")
            # img2img needs the canvas size; cover-crop instead of stretching.
            init = _fit_cover(init_raw, width, height)

        ip_scale = 0.65
        if body.get("ip_adapter_scale") is not None:
            try:
                ip_scale = max(0.0, min(1.0, float(body.get("ip_adapter_scale"))))
            except (TypeError, ValueError):
                ip_scale = 0.65

        # After load_ip_adapter the shared UNet requires image_embeds on every
        # call. For plain txt2img / img2img we pass a dummy image at scale 0.
        # For IP-Adapter, pass the original reference (not a stretched canvas)
        # so a wide sheet or tight portrait does not force that crop.
        ip_kwargs = {}
        if STATE["has_ip"]:
            if mode == "ipadapter" and init_raw is not None:
                if hasattr(STATE["pipe"], "set_ip_adapter_scale"):
                    STATE["pipe"].set_ip_adapter_scale(ip_scale)
                ip_kwargs["ip_adapter_image"] = init_raw
            else:
                if hasattr(STATE["pipe"], "set_ip_adapter_scale"):
                    STATE["pipe"].set_ip_adapter_scale(0.0)
                ip_kwargs["ip_adapter_image"] = Image.new("RGB", (width, height), (128, 128, 128))

        if mode in {"ipadapter", "img2img"} and init is not None:
            if mode == "ipadapter" and STATE["has_ip"]:
                used = "ipadapter"
                images = STATE["pipe"](
                    prompt=prompt,
                    negative_prompt=negative,
                    width=width,
                    height=height,
                    num_inference_steps=steps,
                    guidance_scale=cfg,
                    num_images_per_prompt=n_images,
                    generator=gens if len(gens) > 1 else gens[0],
                    **ip_kwargs,
                ).images
            else:
                used = "img2img"
                images = STATE["img_pipe"](
                    prompt=prompt,
                    negative_prompt=negative,
                    image=init,
                    strength=max(0.25, min(0.85, denoise)),
                    width=width,
                    height=height,
                    num_inference_steps=steps,
                    guidance_scale=cfg,
                    num_images_per_prompt=n_images,
                    generator=gens if len(gens) > 1 else gens[0],
                    **ip_kwargs,
                ).images
        else:
            images = STATE["pipe"](
                prompt=prompt,
                negative_prompt=negative,
                width=width,
                height=height,
                num_inference_steps=steps,
                guidance_scale=cfg,
                num_images_per_prompt=n_images,
                generator=gens if len(gens) > 1 else gens[0],
                **ip_kwargs,
            ).images


    files = _save_jpegs(images, out_dir)
    return {
        "ok": True,
        "files": files,
        "seeds": generator_seeds,
        "seed": generator_seeds[0] if generator_seeds else None,
        "backend_mode": used,
        "width": width,
        "height": height,
        "steps": steps,
        "ip_adapter_scale": ip_scale if used == "ipadapter" else 0.0,
    }


class Handler(BaseHTTPRequestHandler):
    server_version = "NookImageBackend/1.0"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt: str, *args) -> None:
        # Do not log request bodies / prompts / secrets.
        sys.stderr.write("%s %s\n" % (self.address_string(), fmt % args))

    def _send(self, code: int, obj: dict) -> None:
        data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:  # noqa: N802
        if self.path.split("?")[0] == "/health":
            self._send(200, health())
            return
        self._send(404, {"ok": False, "error": "not found"})

    def do_POST(self) -> None:  # noqa: N802
        if self.path.split("?")[0] != "/generate":
            self._send(404, {"ok": False, "error": "not found"})
            return
        length = int(self.headers.get("Content-Length") or 0)
        if length > 2 * 1024 * 1024:
            self._send(413, {"ok": False, "error": "payload too large"})
            return
        raw = self.rfile.read(length) if length else b"{}"
        try:
            body = json.loads(raw.decode("utf-8") or "{}")
        except json.JSONDecodeError:
            self._send(400, {"ok": False, "error": "invalid json"})
            return
        if not isinstance(body, dict):
            self._send(400, {"ok": False, "error": "invalid json object"})
            return
        try:
            result = generate(body)
            self._send(200 if result.get("ok") else 503, result)
        except Exception as exc:
            traceback.print_exc()
            self._send(500, {"ok": False, "error": type(exc).__name__})


def main() -> int:
    if HOST not in {"127.0.0.1", "localhost", "::1"}:
        print("Refusing to bind a non-loopback image backend.", file=sys.stderr)
        return 2
    # Kick off model load in the background so /health is up immediately.
    threading.Thread(target=load_pipeline, name="sdxl-load", daemon=True).start()
    httpd = ThreadingHTTPServer((HOST, PORT), Handler)
    httpd.allow_reuse_address = True
    print(f"Nook image backend on http://{HOST}:{PORT}/  model={MODEL_PATH}", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
