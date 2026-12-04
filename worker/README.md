# hybrid-ui Worker (on-demand Runpod wake)

Stable bookmark: https://hybrid-ui.ksl-nook-box.workers.dev

Flow:

1. Open the bookmark and enter the same 通行碼 used for the phone trial. A wrong PIN does not start or create anything.
2. A correct PIN opens the companion or case UI immediately. It does **not** start or create a Runpod GPU. Grok-only chat is served from the Worker (xAI HTTP if the Worker secret `XAI_API_KEY` or `GROK_API_KEY` is set; otherwise the chat endpoint reports that missing secret and does not pretend to write).
3. A CA-MTL-1 GPU is started or created only after that authenticated session requests image generation (呢個場面, case stills, identity, auto-image after a turn) or the reader picks **本機 7B**. The start happens in the background; the page stays usable and shows an in-thread status such as「顯示卡開緊」or「出緊圖」, never a full-page 開緊機 hold.
4. If the existing pod’s host has no free GPU, the Worker checks live Secure Cloud stock in **CA-MTL-1 only**, creates a new pod on the same network volume (`caibw5rf7f`), and later proxies image / local-7B traffic. Other datacenters are ignored (the volume cannot leave Montreal). Nothing is queued for later, and Auto-Pay is not enabled. The stray A5000 is never started.
5. When a card is already RUNNING and the hybrid UI is healthy, image / local-7B requests are reverse-proxied as before. The PIN is not asked again, and the browser is not sent to a trycloudflare or proxy.runpod.net bookmark. The active pod id is stored in Worker KV (`activePodId`). Env `RUNPOD_POD_ID` stays the fallback id and is not overwritten.
6. Idle-stop scales with the card’s hourly price so an idle window stays close to the A40 baseline (`idleMs = round(300000 * 0.59 / hourlyUsd)`, floor 60s, ceiling 12 minutes). Image / identity POSTs still hold busy for 15 minutes. A first-time 14B download on a strong GPU also holds idle-stop while the heartbeat is fresh.
7. The next visit is the same site, same PIN, same wait, same UI. See `GPU_POLICY.md` for the pick order and hard limits.

## Secrets

Preferred: Worker secrets via Wrangler or the dashboard. Never print or commit values:

- `ACCESS_PIN` — the trial 通行碼
- `RUNPOD_API_KEY` — Runpod REST key used for GET `/v2/pods/{id}` and POST `/v2/pods/{id}/action` (`{"action":"start"|"stop"}`)
- `UPDATE_KEY` — existing shared secret for `/__set-origin` and `/__set-secrets` (not a start button)
- `JUPYTER_PASSWORD` — optional; if unset, the Worker reads it from the pod record when it has to kick `start-all.sh` through Jupyter

If a Worker secret is not bound, the Worker also reads the same names from the `ORIGIN` KV namespace under `secret:<NAME>`. Those KV values can be set with an authenticated `POST /__set-secrets` (`Authorization: Bearer <UPDATE_KEY>`). This is not an unauthenticated start button.

Plain vars: `RUNPOD_POD_ID` (default `c7bc4h867c1x1q`, fallback only), `IDLE_MS` (default `300000`, A40 baseline). The Worker persists `activePodId`, `idleMs`, GPU name, and cost in the `wake_state` KV record so later start/stop/proxy use the new pod.

`/__set-origin` stays bearer-authenticated and never starts the pod. The old box/trycloudflare tunnel path is no longer the entry.

## Deploy

```sh
npx wrangler deploy
# then: npx wrangler secret put ACCESS_PIN
#        npx wrangler secret put RUNPOD_API_KEY
#        keep UPDATE_KEY
```

Live Nook is not deployed from this project. Do not Publish a marketing site.

## Image jobs and the ~100s Runpod proxy timeout

Stills use short async jobs (`POST /api/image`, `POST /api/identity/candidates`)
plus polling. Image JPEGs are fetched from `/api/scene-images/` and
`/api/identity/…` (hundreds of KB), not a long-lived POST body.

`/api/image*` and `/api/identity*` count as activity. A starting POST holds
`busyUntilMs` for 15 minutes so a long generation is not cut off mid-job by
the 5-minute idle cron. Redeploy this Worker for the hold behaviour to go
live; until then, client polling still refreshes `lastActivityMs`. Do not
Publish a marketing site. Live Nook is separate.
