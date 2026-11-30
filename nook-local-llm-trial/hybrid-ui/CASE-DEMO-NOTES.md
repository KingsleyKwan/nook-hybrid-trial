# Case demo PIN wake — deploy checklist

Do not start or stop a Runpod pod as part of this change. Do not print, log, or commit plaintext PINs. Do not copy `demo.pins` into the repo or onto the volume.

The hybrid UI already resolves demo accounts from `demo-pins.json` (hashes only). The Worker accepts the owner PIN or any sha256 in the secret `DEMO_PIN_HASHES`. A demo session uses `logs/accounts/<id>/` and the case page. It does not read or write the owner companion history, identity, or 林晚晴 memory. The Worker no longer attaches `state.originSession` (the owner UI cookie) to browser requests, and a UI 401 is not silently retried as the owner. The ready browser path does not call `ensureOriginSession`; that helper stays only on the Worker's own download probe. The wait page keeps the typed PIN in `sessionStorage` only, then `POST /api/login` on the same origin once the UI is healthy, then clears `sessionStorage`.

## 1. Secret directory

`start-runpod.sh` sets `NOOK_HYBRID_SECRET_DIR` to `/workspace/nook-local-llm-trial/secrets` unless it is already set. The host default, when that variable is unset, is `/home/box/.config/nook-hybrid-ui`.

Copy the existing hash file `demo-pins.json` into the secret directory the process will actually read. Do not copy the plaintext file `demo.pins`.

Do not overwrite:

- `access.pin` (owner PIN)
- identity files or portraits
- GGUF weights
- an existing longer `logs/history.json` (owner companion transcript)

Demo history is only under `logs/accounts/<id>/`. Creating those directories does not replace the owner log.

## 2. Restart the UI

On the pod, after the hash file is in place, restart with:

```sh
nook-local-llm-trial/hybrid-ui/start-runpod.sh
```

Do not start a pod in the background from a laptop session. Do not Publish. Live Nook stays untouched.

## 3. Worker secret and deploy

Set the Worker secret `DEMO_PIN_HASHES` to the `pin_sha256` values already stored in `demo-pins.json`, one hash per line. Commas and other whitespace are also accepted. The value is sha256 hex only. Do not put plaintext PINs in the secret, the source, or the wait page.

Deploy the Worker yourself when wrangler is authenticated (`npx wrangler secret put DEMO_PIN_HASHES`, then `npx wrangler deploy` from `worker/`). This tree does not deploy it.

Until that deploy, the previous Worker can still attach the owner UI cookie. Demo codes are not safe to hand out before the new Worker is live and `demo-pins.json` is on the volume.
