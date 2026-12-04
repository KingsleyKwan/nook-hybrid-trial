# Deploy runbook — in-chat stills on the hybrid trial A40

Times below are Asia/Hong_Kong (UTC+8). Do **not** start, stop, or terminate
any pod from the Grok Bot box unless the user has asked to do that specific
action. This runbook is the later, on-pod procedure.

Live Nook (`https://aurora-bolt-royal-prairie.grok.me`) is not touched.
Do not Publish. Do not enable Auto-Pay. Do not terminate pods or delete
volume `caibw5rf7f`. Do not print `ACCESS_PIN`, `RUNPOD_API_KEY`, Jupyter
passwords, `origin.update.key`, or cookies.

## What to start

Start **only** the existing A40 trial pod:

- Pod id: `c7bc4h867c1x1q` (nook-hybrid-trial-a40, the unique main card), CA-MTL-1, volume `caibw5rf7f` at `/workspace`
- Do **not** start the stray A5000 `hupmwssi0x66u7` (`bitter_pink_gull`)

A40 is $0.59/hour, per-second. The bookmark
https://hybrid-ui.ksl-nook-box.workers.dev still wakes this same pod with
the existing PIN. The 5-minute idle auto-stop stays on; image jobs are
treated as activity / busy so a long gen is not cut off mid-job.

## 1. Copy this package onto the volume

After the A40 is RUNNING, copy from the box package (merge, do not wipe
secrets, the GGUF, or llama-cuda):

```sh
# On the pod, as a sketch — rsync or Jupyter upload of these trees:
#   nook-runpod-bootstrap/nook-local-llm-trial/  →  /workspace/nook-local-llm-trial/
#   nook-runpod-bootstrap/image-gen/             →  /workspace/nook-local-llm-trial/image-gen/
```

New / updated paths to include:

- `hybrid-ui/identity.py`, `hybrid-ui/image_gen.py`, `hybrid-ui/looks/lin_wanqing.json`
- updated `hybrid-ui/server.py`, `hybrid-ui/static/index.html`
- `image-gen/` (this folder)
- updated `start-all.sh` / `stop-all.sh`

Do not overwrite `/workspace/nook-local-llm-trial/secrets/`.

## 2. Install (first time)

If the 7B trial is not already installed, run the existing
`/workspace/nook-local-llm-trial/install.sh` first.

Then, **only on the pod**:

```sh
/workspace/nook-local-llm-trial/image-gen/install.sh
```

This creates `image-gen-venv` with `--system-site-packages` (reuses the
image PyTorch; does not re-download CUDA wheels), then downloads:

- Animagine XL 3.1 (~6.94 GiB)
- SDXL text encoders / tokenizers from `stabilityai/stable-diffusion-xl-base-1.0` (~2.5–3 GiB)
- IP-Adapter Plus SDXL (~1–2 GiB)

Leave this off the Grok Bot box.

## 3. Start services

```sh
/workspace/nook-local-llm-trial/start-all.sh
```

Starts llama-server on `127.0.0.1:9931`, the PIN-gated UI on `0.0.0.0:9932`,
and the image backend on `127.0.0.1:9933` (if the checkpoint is present).
The backend may still be loading weights for 1–2 minutes; `/health` stays
up and reports `ready: false` until then. The Worker bookmark should not
advertise raw `proxy.runpod.net` URLs.

## 4. Smoke (localhost, SFW)

```sh
/workspace/nook-local-llm-trial/image-gen/smoke_test.sh
```

This waits for the backend, generates 2–4 identity portraits (and a sheet
if IP-Adapter/img2img is up), auto-keeps the first portrait **only for this
smoke**, then generates one covered SFW 呢個場面 still. In the real UI the
user must pick KEEP themselves (or upload a portrait) before 呢個場面 is
enabled.

Optional UI check after that: open the usual bookmark, enter the PIN, use
「生成樣貌」if you want a fresh KEEP, then 「呢個場面」.

## 5. Stop when idle

Leave the Worker 5-minute idle auto-stop in place, or stop **only** this
A40 (`{"action":"stop"}` on `c7bc4h867c1x1q`) once you are done. Do not
terminate. Do not delete the volume. Do not start or stop the A5000.

## Disk / VRAM fit

| Piece | Disk | VRAM (A40 48 GB) |
|---|---|---|
| Qwen2.5-7B-Instruct Q4_K_M + llama.cpp CUDA | ~4.7 GiB + ~0.2 GiB | ~7–8 GB (ctx 8192, q8 KV, ngl 999) |
| Animagine XL 3.1 fp16 | ~6.94 GiB | ) |
| SDXL text encoders (hf cache) | ~2.5–3 GiB | } ~10–12 GB for SDXL at 832×1216 |
| IP-Adapter Plus SDXL | ~1–2 GiB | ) |
| image-gen venv (no extra torch) | small | — |
| **Total vs 40 GB volume / 48 GB VRAM** | **~15–18 GiB used; slack left** | **~20 GB combined; no need to unload the 7B** |

## Cost estimate (install + first smoke)

A40 = $0.59/hour, per-second. Rough wall time:

- Pod wake: 1–2 min
- Image install (downloads ~10–12 GiB on a datacenter link): 5–12 min
- First model load: 1–2 min
- 4 portraits + 1 sheet + 1 scene (28-step Euler a): 2–4 min
- If the 7B `install.sh` also still needs to run: add 5–10 min

Budget **0.20–0.40 GPU-hours ≈ $0.12–$0.24**, and allow up to **~$0.50–$1.00**
for a cautious first session (retries, browsing the bookmark, a couple of
extra stills). Volume storage (~$5.60/month for 40 GB) is unchanged.

## Worker notes (image payloads / 100s proxy timeout)

The Runpod HTTP proxy on `*.proxy.runpod.net` can drop requests around
**100 seconds**. That is why:

- `POST /api/image` and `POST /api/identity/candidates` return a `job_id`
  immediately; the browser polls `GET /api/image/jobs/<id>` every 2 seconds
  (short requests).
- The JPEG is fetched from `GET /api/scene-images/<id>.jpg` (or the
  candidate URLs), typically a few hundred KB, not a huge base64 body.
- The UI ↔ backend call is **localhost:9933**, so it is not subject to the
  100s proxy cap. Cold load belongs in `start-all.sh`, not in the first
  user request.

`worker/worker.js` was updated so `/api/image*` and `/api/identity*` count
as activity, and a starting POST **holds** `busyUntilMs` for 15 minutes
(so a long gen is not killed by the 5-minute idle cron if the tab drops).
That Worker change is **source-only until redeployed**; it was not
published from this work. Until redeploy, client polling still refreshes
`lastActivityMs` on the already-deployed Worker, which is usually enough
while the tab stays open.

Do not advertise raw `proxy.runpod.net` or trycloudflare URLs as the bookmark.
