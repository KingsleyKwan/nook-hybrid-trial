#!/usr/bin/env bash
# First-smoke on the A40 after install. Generates identity candidates (2–4
# portraits + a sheet attempt), auto-keeps the first for pipeline verification,
# then requests one SFW 呢個場面 still via localhost (not the public proxy).
# Does not print secrets. Does not start/stop the pod.
set -euo pipefail
TRIAL="${NOOK_TRIAL_ROOT:-/workspace/nook-local-llm-trial}"
HOST=127.0.0.1
PORT="${NOOK_HYBRID_UI_PORT:-9932}"
IMG=127.0.0.1:9933

echo "waiting for image backend to be ready (first load can take 1–2 minutes)…"
ok=0
for _ in $(seq 1 180); do
  body="$(curl -sf --max-time 2 "http://${IMG}/health" || true)"
  if echo "$body" | grep -q '"ready": true'; then
    ok=1
    break
  fi
  sleep 2
done
if [[ "$ok" -ne 1 ]]; then
  echo "ERROR: image backend never became ready. See $TRIAL/logs/image-backend.log" >&2
  exit 1
fi

# Prefer talking to image_gen via a short Python helper on localhost.
export NOOK_IMAGE_BACKEND="http://${IMG}"
export PYTHONPATH="$TRIAL/hybrid-ui${PYTHONPATH:+:$PYTHONPATH}"
python3 - <<'PY'
import json, sys
sys.path.insert(0, "/workspace/nook-local-llm-trial/hybrid-ui")
import image_gen, identity

st = image_gen.backend_status()
print("backend:", json.dumps({k: st[k] for k in st if k != "error"}, ensure_ascii=False))
assert st.get("ready"), "backend not ready"

job = image_gen.start_candidate_job(count=4, include_sheet=True)
print("candidates job:", job.get("job_id"), job.get("status"), job.get("error"))
if not job.get("job_id"):
    sys.exit(2)
# Poll
import time
for _ in range(120):
    j = image_gen.get_job(job["job_id"])
    if j and j.get("status") in {"done", "error"}:
        break
    time.sleep(2)
j = image_gen.get_job(job["job_id"])
print("candidates status:", (j or {}).get("status"), "n=", len((j or {}).get("candidates") or []), "err=", (j or {}).get("error"))
if not j or j.get("status") != "done" or len(j.get("candidates") or []) < 2:
    sys.exit(3)
kept = identity.keep_candidate(j["candidates"][0]["id"])
print("kept:", kept.get("has_portrait"), kept.get("portrait_url"), "sheet=", kept.get("has_sheet"))
assert kept.get("has_portrait")

scene = image_gen.start_scene_job(hint="standing by the window at night, holding a teacup", history=[], cover=True)
print("scene job:", scene.get("job_id"), scene.get("status"), scene.get("error"))
if not scene.get("job_id"):
    sys.exit(4)
for _ in range(90):
    s = image_gen.get_job(scene["job_id"])
    if s and s.get("status") in {"done", "error"}:
        break
    time.sleep(2)
s = image_gen.get_job(scene["job_id"])
print("scene status:", (s or {}).get("status"), "url=", (s or {}).get("image_url"), "mode=", (s or {}).get("backend_mode"), "ref=", (s or {}).get("reference_kind"), "err=", (s or {}).get("error"))
if not s or s.get("status") != "done" or not s.get("image_url"):
    sys.exit(5)
print("SMOKE OK")
PY
