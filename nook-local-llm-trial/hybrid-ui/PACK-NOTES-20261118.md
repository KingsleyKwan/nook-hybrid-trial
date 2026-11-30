# Hybrid trial pack — 2026-11-18

This package is ready for a **single PIN-wake volume deploy**. It is **not live** until that copy. Do **not** start a Runpod pod while packing. Do **not** touch live Nook. Do **not** Publish. Do **not** print secrets.

## What this pack adds (on top of already-landed dialogue naturalness)

1. Short-term scene state (already landed) + **long-term memory** that survives 開新對話.
2. **旁白 typography** (`{nar}` / `{thought}` / `{act}` / 「」) with distinct CSS, original to this trial.
3. **Story-synced AI puppet** panel: auto mid-shot still after visual scene-state changes, same Animagine / IP-Adapter backend as 「呢個場面」. Manual button remains. Not a Live2D rig.

## Later single PIN-wake checklist

1. Start / resume the trial pod only after Kingsley enters the PIN once. Do not start a card in the background.
2. Copy this trial tree onto the volume, for example rsync of `nook-local-llm-trial/` (code, `hybrid/`, `hybrid-ui/` including new `long_term_memory.py`, `prose_markup.py`, `static/index.html`, `static/puppet-placeholder.jpg`, updated prompts).
3. **Do not overwrite:**
   - volume secrets / PIN / Grok home (`secrets/`, `NOOK_HYBRID_SECRET_DIR`)
   - GGUF weights
   - `llama-cuda` (or other compiled llama binaries)
   - a longer volume `hybrid-ui/logs/history.json`
   - kept identity under `hybrid-ui/logs/identity/lin_wanqing/` (portrait / sheet)
   - any existing `hybrid-ui/logs/memory/` long-term memory already on the volume
4. `puppet-placeholder.jpg` is only a UI fallback under `hybrid-ui/static/`. Never copy it over the kept identity portrait.
5. Restart the UI with **`hybrid-ui/start-runpod.sh` only** (binds `0.0.0.0:9932`, PIN gate). Do not use `start.sh` for the public trial.
6. Confirm `/api/status` comes up, then smoke: 開新對話 keeps memory file, bubbles have no `<nook_state>` / `<nook_memory>`, puppet stage updates after a visual change, 「呢個場面」 still works, 顯示更多 still adds 10, last 10 exchanges show and scroll to bottom on load.
7. Live Nook (`https://aurora-bolt-royal-prairie.grok.me`) stays untouched.

## Reset vs memory (after deploy)

- `/api/reset` / 開新對話: archives `history.json` + `scene-state.json`, resets location / clothing / pose / unfinished beat / short-term meters, clears the puppet still back to the identity portrait. **Long-term memory file is kept.** A durable `relationship_stage` copy is restored into the new scene.
- Image jobs for the puppet start only from an already-running pod while the UI is in use. They never start a pod.
