# Nook hybrid trial — automatic GPU pick (CA-MTL-1 only)

Kingsley asked for full automation: when he wants to use the bookmark, check for a free GPU and use it; if the only option is a more expensive but stronger card, use a stronger local AI; scale idle-stop by the price gap so session cost stays close to the A40 baseline.

This policy is enforced by the `hybrid-ui` Worker when an authenticated session actually needs a GPU (image generation or 本機 7B), not on PIN entry or Grok-only chat. It must **not** start or create a pod in the background while he is away, and must not start one just because the bookmark was opened or a correct PIN was entered.

## Hard limits

- Only Secure Cloud in **CA-MTL-1** (volume `caibw5rf7f` cannot leave this datacenter).
- Attach that same network volume at `/workspace`. Never delete or resize it.
- Correct PIN only. Wrong PIN does not start or create anything.
- Do **not** use deploy-when-available `queue` (a pod must not appear hours later and start billing while he is gone).
- Do **not** start the stray pod `hupmwssi0x66u7` (`bitter_pink_gull`).
- Do **not** enable Auto-Pay, Publish, or change live Nook 1.0.1.
- Never print API keys, PINs, Jupyter passwords, or other secrets.
- Price cap for auto-create: **$5.00/hr USD**. Cards above that (B200, B300, etc.) are skipped even if in stock.
- One GPU, count 1.

## When the existing pod fails

A stopped pod stays pinned to its original host. `POST /v2/pods/{id}/action` `{"action":"start"}` can return 400 “There are not enough free GPUs on the host machine” even when another host in CA-MTL-1 has a card.

Wake order:

1. Try to start the active Nook trial pod (KV `activePodId`, fallback var `RUNPOD_POD_ID`, currently `c7bc4h867c1x1q`).
2. If it starts or is already coming up, use it and set idle from that pod’s hourly `cost`.
3. If start fails for host capacity (or the pod is gone), query  
   `GET /v2/catalog/gpus?include=AVAILABILITY&product=POD&count=1`  
   (and/or `GET /v2/catalog/datacenters?regions=CA&include=GPU_AVAILABILITY` if that path works — some accounts get 422; prefer whichever works) and keep only CA-MTL-1 rows with availability in `{LOW,MEDIUM,HIGH}`.
4. Create a **new** pod in CA-MTL-1 with the same image, disk, ports, start command, Jupyter, and volume. Store the new id as `activePodId`. Proxy and stop must use this id (the public URL is `https://{podId}-9932.proxy.runpod.net`).
5. If nothing on the allowlist is in stock in CA-MTL-1, keep the wait page on「而家開唔到」and do not create a pod.

After the new pod is RUNNING and the hybrid UI is ready, previous EXITED Nook trial pods we created (name prefix `nook-hybrid-trial`) may be terminated to avoid clutter. Never terminate the volume, a running pod, or `hupmwssi0x66u7`.

## Pick order (cheapest suitable class first; step up only if that class is out)

Prefer a card that can run the current 7B + SDXL stack at a cost close to the baseline. Only then step up to a stronger (usually more expensive) card.

**Standard (48GB class)** — Qwen2.5-7B-Instruct Q4_K_M + Animagine XL 3.1 / SDXL, same hybrid pipeline (Grok writes first). Prefer lower price among in-stock cards in this class:

| id | typical USD/hr |
| --- | --- |
| NVIDIA A40 | 0.59 (baseline) |
| NVIDIA RTX A6000 | 0.69 |
| NVIDIA L40 | 0.82 |
| NVIDIA L40S | 1.09 |
| NVIDIA RTX 6000 Ada Generation | 1.09 |
| NVIDIA RTX PRO 5000 | 0.96 |

**Budget (24GB)** — only if no standard 48GB card is in stock in CA-MTL-1. Qwen2.5-7B. Image gen if it fits; otherwise load 7B and SDXL sequentially, do not assume both stay in VRAM.

| id | typical USD/hr |
| --- | --- |
| NVIDIA RTX A5000 | 0.27 |
| NVIDIA GeForce RTX 4090 | 0.89 |

**Strong (80GB class)** — only if no standard 48GB card is in stock (budget 24GB is optional fallback before this if you want lower spend; prefer 48GB over 24GB when both exist; if only 80GB is in stock, use it). Stronger local fallback: Qwen2.5-14B-Instruct Q4 if it fits on the 40GB volume without deleting the 7B; Qwen2.5-32B-Instruct Q4 only if free space remains after 7B + SDXL (volume is 40GB — 32B may not fit). If a larger GGUF cannot be downloaded, keep 7B and use higher-quality image settings (or FLUX only if disk allows). First-time download happens on that session and must hold the busy/idle window so the pod is not stopped mid-download.

| id | typical USD/hr |
| --- | --- |
| NVIDIA A100 80GB PCIe | 2.09 |
| NVIDIA A100-SXM4-80GB | 2.19 |
| NVIDIA H100 PCIe | 2.89 |
| NVIDIA H100 80GB HBM3 (H100 SXM) | 4.39 |

Skip anything priced above $5/hr.

## Idle stop (keep idle-window cost close to A40)

Baseline: A40 **$0.59/hr**, idle **5 minutes** (`300000` ms).  
An idle window on A40 costs about `$0.59 * 5/60 ≈ $0.049`.

```
idleMs = round(300000 * 0.59 / hourlyUsd)
```

- Floor: **60 seconds** (so a short pause is not killed instantly; H100 SXM at $4.39 would otherwise be ~40s).
- Ceiling: **12 minutes** (cheap 24GB cards).
- Use the pod’s actual `cost` from GET pod when known; otherwise the catalog secure price.
- Idle is measured after the UI is ready and from last proxied activity, same as today. Boot time is already billed; do not also consume the whole idle window during boot (waiting users still refresh activity only while a GPU is actually coming up).
- Image / identity POSTs still hold busy (15 minutes) so a long gen is not cut off.
- The wait page should show which GPU is starting (type + USD/hr) and the idle window that will apply, in zh-Hant.

Examples: A40 → 5 min; L40 $0.82 → ~3.6 min; A5000 $0.27 → ~11 min; H100 SXM $4.39 → floor 60s.

## Create-pod shape (official v2)

`POST https://api.runpod.io/v2/pods`

```json
{
  "name": "nook-hybrid-trial",
  "image": "runpod/pytorch:1.0.2-cu1281-torch280-ubuntu2404",
  "cloud": "SECURE",
  "gpu": { "id": "<catalog gpu id>", "count": 1 },
  "dataCenterIds": ["CA-MTL-1"],
  "disk": 30,
  "ports": ["9932/http", "8888/http"],
  "startJupyter": true,
  "mounts": { "network": [{ "volumeId": "caibw5rf7f", "path": "/workspace" }] }
}
```

Copy entrypoint/cmd/env (including Jupyter password if required) from the existing trial pod in code; never log env values. Entrypoint stays `/opt/nvidia/nvidia_entrypoint.sh`. Cmd starts `start-all.sh` then `/start.sh`, as already set on the main card `c7bc4h867c1x1q`.

## Bookmark / live Nook

Existing bookmark: https://hybrid-ui.ksl-nook-box.workers.dev  
Worker name `hybrid-ui`, KV `ORIGIN` `cced3107b93544668e395675365903a4`.  
Canonical source: `/workspace/nook-runpod-bootstrap/worker/worker.js`.  
Live Nook at https://aurora-bolt-royal-prairie.grok.me is untouched.
