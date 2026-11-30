# Nook hybrid trial — still-image backend

Local SDXL stack for the PIN-gated hybrid trial. Copied onto the CA-MTL-1
volume as `/workspace/nook-local-llm-trial/image-gen/`.

Live Nook is not changed. Do not Publish. Do not start the pod from this folder.
Do not download weights on the Grok Bot box; `install.sh` is for the A40 volume.

## What this adds

The chat UI can show a 呢個場面 still in the thread, after the user has a
**visual identity anchor** for 林晚晴 (28, adult nurse, original look):

1. **換圖 / AI 生成樣貌** — 2–4 3:4 head-and-shoulders portraits. The user
   picks KEEP. A FRONT+3/4 identity sheet is generated alongside when possible.
2. **上傳圖片** — an adult portrait (or sheet) can be the anchor instead.
3. **呢個場面** is wired only after that anchor exists. It is an **image-edit**
   against the sheet or portrait (IP-Adapter Plus, falling back to img2img),
   not a fresh text-to-image. The prompt is a short visual beat card
   (identity lock, style lock, scene, light, pose, camera, delta vs the
   previous still). Chat lines, scenario prose, and personality are not dumped
   into the prompt. Style chips only add lighting/rendering and must not
   overwrite locked traits (brown eyes, long hair, adult 28). Default style
   is 柔光細緻動漫 — an illustration, not a cinematic photograph.

## Default model

| Item | Choice |
|---|---|
| Runtime | `sdxl_server.py` (stdlib HTTP, 127.0.0.1:9933) on the Runpod PyTorch image |
| Checkpoint | [Animagine XL 3.1](https://huggingface.co/cagliostrolab/animagine-xl-3.1) (`animagine-xl-3.1.safetensors`, ~6.94 GiB) |
| Sampler | Euler a, 28 steps, CFG 6, fp16 |
| Identity | IP-Adapter Plus SDXL (`ip-adapter-plus_sdxl_vit-h`), with img2img fallback |
| Portrait crop | 768×1024 (3:4) head-and-shoulders, one adult, face large, looking at viewer |
| Scene crop | 832×1216 mid-full / environmental |
| Sheet | 1536×768 FRONT + 3/4, no labels or signage |

Fits beside Qwen2.5-7B-Instruct Q4_K_M on an A40 48 GB (LLM ≈ 7–8 GB VRAM,
SDXL ≈ 10–12 GB; both can stay loaded). On the 40 GB volume, expect about
15–18 GiB used once the 7B GGUF, Animagine, SDXL encoders, and IP-Adapter
are present — slack remains for logs and stills.

## Commands (on the pod)

```sh
/workspace/nook-local-llm-trial/image-gen/install.sh   # first time only
/workspace/nook-local-llm-trial/image-gen/start.sh      # also called from start-all.sh
/workspace/nook-local-llm-trial/image-gen/smoke_test.sh # one identity batch + one SFW scene
/workspace/nook-local-llm-trial/image-gen/stop.sh
```

See `RUNBOOK.md` for the exact first-deploy steps, pod id, and cost estimate.
