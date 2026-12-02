
import json, os, re, sys, tomllib, pathlib, subprocess, urllib.request, urllib.parse
from datetime import datetime, timezone, timedelta

HKT = timezone(timedelta(hours=8))
VOLUME_ID = "caibw5rf7f"
DATACENTER = "CA-MTL-1"
STRAY_IDS = {"hupmwssi0x66u7"}
STRAY_NAMES = {"bitter_pink_gull"}
NAME_RE = re.compile(r"^nook-hybrid-trial(?:-.*)?$", re.I)
BASELINE_USD = 0.59
BASELINE_IDLE_MS = 300_000
IDLE_FLOOR_MS = 60_000
IDLE_CEILING_MS = 12 * 60 * 1000
BOOT_GRACE_MS = 10 * 60 * 1000
NO_ACTIVITY_MS = IDLE_CEILING_MS
IMAGE_HOLD_MS = 15 * 60 * 1000
UNUSUAL_MS = 3 * 60 * 60 * 1000
LOGS_SINCE = "20m"
BLIND_LOG_TTL_MS = 35 * 60 * 1000
SECRET_VAL_RE = re.compile(r"(rpa_[A-Za-z0-9]+|Bearer\s+\S+)", re.I)
IMAGE_RE = re.compile(
    r"(sdxl|image-gen|image-backend|image_gen|/api/image|txt2img|ip-?adapter|animagine|diffus)",
    re.I,
)
CHAT_RE = re.compile(r"(/api/chat|hybrid-ui|llama|grok_writer|POST /api/)", re.I)
BOOT_RE = re.compile(
    r"(image pull|pulling |creating container|starting container|Container created|boot)",
    re.I,
)
RUNNING_STATUSES = {
    "RUNNING", "STARTING", "PROVISIONING", "QUEUED", "INITIALIZING", "CREATED",
}
STOPPED_STATUSES = {"EXITED", "STOPPED", "TERMINATED"}

def scrub(s):
    if s is None:
        return ""
    return SECRET_VAL_RE.sub("<secret>", str(s))

def compute_idle_ms(hourly):
    try:
        p = float(hourly)
    except (TypeError, ValueError):
        return BASELINE_IDLE_MS
    if not (p > 0):
        return BASELINE_IDLE_MS
    ms = int(round((BASELINE_IDLE_MS * BASELINE_USD) / p))
    return min(IDLE_CEILING_MS, max(IDLE_FLOOR_MS, ms))

def parse_iso(value):
    if not value:
        return None
    s = str(value).strip()
    if " +0000 UTC" in s:
        s = s.replace(" +0000 UTC", "Z").replace(" ", "T", 1)
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)

def fmt_hkt(dt):
    if dt is None:
        return None
    return dt.astimezone(HKT).strftime("%Y-%m-%d %H:%M HKT")

def now_utc():
    return datetime.now(timezone.utc)

def ms_ago(dt, now=None):
    if dt is None:
        return None
    now = now or now_utc()
    return int((now - dt).total_seconds() * 1000)

def load_key():
    for name in ("RUNPOD_API_KEY", "RUNPOD_APIKEY"):
        val = os.environ.get(name)
        if val and str(val).strip():
            return str(val).strip()
    path = pathlib.Path.home().joinpath(".runpod/config.toml")
    if path.is_file():
        cfg = tomllib.loads(path.read_text())
        key = cfg.get("apikey") or cfg.get("apiKey") or cfg.get("api_key")
        if key:
            return key
    raise RuntimeError("runpod api key missing (env and config.toml)")

def http_json(url, key, timeout=30):
    req = urllib.request.Request(
        url,
        headers={"Authorization": "Bearer " + key, "Accept": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode()), resp.status

def fetch_v2(key):
    pods = []
    cursor = None
    for _ in range(20):
        url = "https://api.runpod.io/v2/pods"
        if cursor:
            url += "?cursor=" + urllib.parse.quote(str(cursor))
        data, _ = http_json(url, key)
        batch = data.get("pods") or []
        if not isinstance(batch, list):
            raise RuntimeError("v2 pods response was not a list")
        pods.extend(batch)
        pag = data.get("pagination") or {}
        if not pag.get("hasNextPage"):
            return pods
        cursor = pag.get("nextCursor") or pag.get("cursor") or pag.get("next")
        if not cursor:
            raise RuntimeError("v2 said hasNextPage but returned no cursor")
    raise RuntimeError("v2 pagination exceeded 20 pages; not all pods read")

def run_cmd(args, timeout=60):
    env = os.environ.copy()
    home_bin = str(pathlib.Path.home() / ".local/bin")
    env["PATH"] = home_bin + os.pathsep + env.get("PATH", "")
    p = subprocess.run(args, capture_output=True, text=True, timeout=timeout, env=env)
    out = scrub(p.stdout or "")
    err = scrub(p.stderr or "")
    return p.returncode, out, err

def normalize_v2(pod):
    mounts = ((pod.get("mounts") or {}).get("network")) or []
    vol_ids = []
    for m in mounts:
        if isinstance(m, dict) and m.get("volumeId"):
            vol_ids.append(str(m["volumeId"]))
    gpu = pod.get("gpu") or {}
    machine = pod.get("machine") or {}
    dc = pod.get("dataCenterId") or machine.get("dataCenterId") or ""
    runtime = pod.get("runtime")
    uptime = None
    if isinstance(runtime, dict):
        uptime = runtime.get("uptimeInSeconds")
    return {
        "id": str(pod.get("id") or ""),
        "name": str(pod.get("name") or ""),
        "status": str(pod.get("status") or "").upper(),
        "desiredStatus": "",
        "runtimeStatus": "",
        "startedAt": pod.get("startedAt"),
        "createdAt": pod.get("createdAt"),
        "cost": pod.get("cost"),
        "gpu": str(gpu.get("id") or pod.get("gpuId") or ""),
        "gpuCount": gpu.get("count") or pod.get("gpuCount") or 0,
        "dataCenterId": str(dc),
        "volumeIds": vol_ids,
        "uptimeInSeconds": uptime,
        "source": "v2",
    }

def normalize_ctl_list(pod):
    return {
        "id": str(pod.get("id") or ""),
        "name": str(pod.get("name") or ""),
        "status": str(pod.get("desiredStatus") or pod.get("runtimeStatus") or "").upper(),
        "desiredStatus": str(pod.get("desiredStatus") or "").upper(),
        "runtimeStatus": str(pod.get("runtimeStatus") or "").lower(),
        "startedAt": pod.get("startedAt") or pod.get("lastStartedAt"),
        "createdAt": pod.get("createdAt"),
        "cost": pod.get("costPerHr") or pod.get("cost"),
        "gpu": str(pod.get("gpuId") or ""),
        "gpuCount": pod.get("gpuCount") or 0,
        "dataCenterId": "",
        "volumeIds": [],
        "uptimeInSeconds": None,
        "source": "runpodctl",
    }

def enrich_from_get(item):
    code, out, err = run_cmd(
        [
            "runpodctl", "pod", "get", item["id"],
            "--include-network-volume", "--include-machine", "-o", "json",
        ],
        timeout=45,
    )
    if code != 0 or not out.strip():
        item["getError"] = (err or out or "pod get failed")[:200]
        return item
    try:
        data = json.loads(out)
    except json.JSONDecodeError:
        item["getError"] = "pod get returned non-json"
        return item
    machine = data.get("machine") or {}
    if not item.get("dataCenterId"):
        item["dataCenterId"] = str(machine.get("dataCenterId") or data.get("dataCenterId") or "")
    nv = data.get("networkVolume") or {}
    vol_id = nv.get("id") or data.get("networkVolumeId")
    if vol_id and vol_id not in item["volumeIds"]:
        item["volumeIds"].append(str(vol_id))
    if not item.get("startedAt"):
        item["startedAt"] = data.get("startedAt") or data.get("lastStartedAt")
    if item.get("cost") is None:
        item["cost"] = data.get("costPerHr") or data.get("cost")
    if not item.get("gpu"):
        item["gpu"] = str(data.get("gpuId") or "")
    if data.get("desiredStatus"):
        item["desiredStatus"] = str(data["desiredStatus"]).upper()
    if data.get("runtimeStatus"):
        item["runtimeStatus"] = str(data["runtimeStatus"]).lower()
    if data.get("desiredStatus") and not item.get("status"):
        item["status"] = str(data["desiredStatus"]).upper()
    return item

def fetch_runpodctl_all():
    code, out, err = run_cmd(["runpodctl", "pod", "list", "--all", "-o", "json"], timeout=60)
    if code != 0:
        raise RuntimeError("runpodctl pod list failed: " + (err or out or "unknown")[:300])
    data = json.loads(out)
    if not isinstance(data, list):
        raise RuntimeError("runpodctl pod list did not return a list")
    return [normalize_ctl_list(p) for p in data]

def is_running(item):
    status = (item.get("status") or "").upper()
    desired = (item.get("desiredStatus") or "").upper()
    runtime = (item.get("runtimeStatus") or "").lower()
    if status in RUNNING_STATUSES or desired == "RUNNING":
        return True
    if runtime in {"running", "initializing"}:
        return True
    return False

def is_booting(item):
    status = (item.get("status") or "").upper()
    runtime = (item.get("runtimeStatus") or "").lower()
    if status in {"STARTING", "PROVISIONING", "QUEUED", "INITIALIZING"}:
        return True
    if runtime == "initializing":
        return True
    return False

def classify(item):
    pid = item.get("id") or ""
    name = item.get("name") or ""
    if pid in STRAY_IDS or name.lower() in STRAY_NAMES:
        return "stray"
    name_ok = bool(NAME_RE.match(name))
    vols = item.get("volumeIds") or []
    dc = item.get("dataCenterId") or ""
    if name_ok:
        if vols and VOLUME_ID not in vols:
            return "unexpected"
        if dc and dc != DATACENTER:
            return "unexpected"
        return "allowed"
    return "unexpected"

def gpu_class_key(item):
    parts = []
    gpu = item.get("gpu")
    if isinstance(gpu, dict):
        parts.extend([gpu.get("id") or "", gpu.get("name") or ""])
    else:
        parts.append(gpu or "")
    parts.append(item.get("gpuId") or "")
    parts.append(item.get("name") or "")
    raw = " ".join(str(p) for p in parts).upper()
    if "A40" in raw and "A4000" not in raw:
        return "A40"
    if "H100" in raw:
        return "H100"
    if "A5000" in raw:
        return "A5000"
    if "A100" in raw:
        return "A100"
    if "L40S" in raw:
        return "L40S"
    if "L40" in raw:
        return "L40"
    label = str(item.get("gpu") or item.get("gpuId") or "UNKNOWN").strip() or "UNKNOWN"
    if isinstance(item.get("gpu"), dict):
        label = str(item["gpu"].get("id") or item["gpu"].get("name") or label)
    return label

def mounts_trial_volume(item):
    vols = item.get("volumeIds") or []
    if VOLUME_ID in vols:
        return True
    if str(item.get("networkVolumeId") or "") == VOLUME_ID:
        return True
    return False

def pick_duplicate_keeper(pods):
    def sort_key(p):
        vol = 0 if mounts_trial_volume(p) else 1
        started = parse_iso(p.get("startedAt")) or datetime.max.replace(tzinfo=timezone.utc)
        created = parse_iso(p.get("createdAt")) or started
        return (vol, started, created, p.get("id") or "")
    return sorted(pods, key=sort_key)[0]

def duplicate_running_stop_plan(items, running_fn=None):
    """If more than one pod of the same GPU class is RUNNING, keep one and Stop the rest."""
    is_run = running_fn or is_running
    groups = {}
    for item in items or []:
        if not is_run(item):
            continue
        if not item.get("id"):
            continue
        groups.setdefault(gpu_class_key(item), []).append(item)
    keepers = []
    stops = []
    for _cls, group in groups.items():
        if len(group) <= 1:
            continue
        keeper = pick_duplicate_keeper(group)
        keepers.append(keeper)
        for pod in group:
            if pod.get("id") != keeper.get("id"):
                stops.append(pod)
    return keepers, stops

def should_blind_log_stop(logs_ok, up_ms, ttl_ms=BLIND_LOG_TTL_MS):
    if logs_ok:
        return False
    if up_ms is None:
        return False
    try:
        return int(up_ms) >= int(ttl_ms)
    except (TypeError, ValueError):
        return False

def describe_gpu(item):
    count = item.get("gpuCount") or 0
    gpu = item.get("gpu") or "GPU"
    if count and int(count) > 1:
        return "%sx %s" % (count, gpu)
    return gpu

def fmt_cost(item):
    try:
        return "$%.2f/hr" % float(item.get("cost"))
    except (TypeError, ValueError):
        return "unknown price"

def fmt_idle(ms):
    sec = int(round(ms / 1000.0))
    if sec < 120:
        return "%s 秒" % sec
    return "%s 分鐘" % max(1, int(round(sec / 60.0)))

def fmt_dur(ms):
    if ms is None or ms < 0:
        return "未知時間"
    sec = int(ms / 1000)
    if sec < 120:
        return "約 %s 秒" % sec
    mins = sec // 60
    if mins < 120:
        return "約 %s 分鐘" % mins
    hours = mins / 60.0
    return "約 %.1f 小時" % hours

def parse_log_ts(value):
    dt = parse_iso(value)
    if dt:
        return dt
    if value is None:
        return None
    try:
        n = float(value)
    except (TypeError, ValueError):
        return None
    if n > 1e12:
        n = n / 1000.0
    try:
        return datetime.fromtimestamp(n, tz=timezone.utc)
    except (OverflowError, OSError, ValueError):
        return None

def recent_logs(pid):
    code, out, err = run_cmd(
        [
            "runpodctl", "pod", "logs", pid,
            "--since", LOGS_SINCE, "--source", "both",
            "--max-wait", "8s", "-o", "json",
        ],
        timeout=40,
    )
    if code != 0:
        return {"ok": False, "error": (err or out or "logs failed")[:200]}
    last_container = None
    last_any = None
    image_job = False
    chat_job = False
    bootish = False
    text = out.strip()
    if not text:
        return {
            "ok": True,
            "lastContainerMsAgo": None,
            "lastAnyMsAgo": None,
            "imageJob": False,
            "chatJob": False,
            "bootish": False,
            "lines": 0,
        }
    lines = 0
    for raw in text.splitlines():
        raw = raw.strip()
        if not raw:
            continue
        line_txt = raw
        ts = None
        source = ""
        try:
            obj = json.loads(raw)
            if isinstance(obj, dict):
                ts = parse_log_ts(obj.get("ts") or obj.get("timestamp") or obj.get("time"))
                source = str(obj.get("source") or "")
                line_txt = str(obj.get("line") or obj.get("message") or "")
        except json.JSONDecodeError:
            pass
        lines += 1
        if ts is not None:
            if last_any is None or ts > last_any:
                last_any = ts
            if source.lower() != "system":
                if last_container is None or ts > last_container:
                    last_container = ts
        if IMAGE_RE.search(line_txt):
            image_job = True
        if CHAT_RE.search(line_txt):
            chat_job = True
        if BOOT_RE.search(line_txt):
            bootish = True
    now = now_utc()
    return {
        "ok": True,
        "lastContainerMsAgo": ms_ago(last_container, now),
        "lastAnyMsAgo": ms_ago(last_any, now),
        "imageJob": image_job,
        "chatJob": chat_job,
        "bootish": bootish,
        "lines": lines,
    }

def stop_pod_rest(pid, key):
    url = "https://api.runpod.io/v2/pods/%s/action" % pid
    body = json.dumps({"action": "stop"}).encode()
    req = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={
            "Authorization": "Bearer " + key,
            "Accept": "application/json",
            "Content-Type": "application/json",
        },
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        raw = resp.read().decode()
        data = json.loads(raw) if raw.strip() else {}
        return data, resp.status

def stop_pod(pid):
    try:
        key = load_key()
        data, status = stop_pod_rest(pid, key)
        st = str((data or {}).get("status") or (data or {}).get("desiredStatus") or "").upper()
        if status < 300:
            if st in RUNNING_STATUSES:
                return False, "stop API ran but pod still %s" % st
            return True, "stopped"
    except Exception as e:
        rest_err = scrub(str(e))[:200]
    else:
        rest_err = "stop API status unexpected"
    code, out, err = run_cmd(["runpodctl", "pod", "stop", pid, "-o", "json"], timeout=60)
    if code != 0:
        return False, ((err or out or "stop failed") + " / rest: " + rest_err)[:300]
    code2, out2, err2 = run_cmd(["runpodctl", "pod", "get", pid, "-o", "json"], timeout=45)
    if code2 == 0 and out2.strip():
        try:
            data = json.loads(out2)
            st = str(data.get("desiredStatus") or data.get("status") or "").upper()
            rt = str(data.get("runtimeStatus") or "").lower()
            if st in STOPPED_STATUSES or rt == "stopped":
                return True, "stopped"
            if st == "RUNNING" or rt in {"running", "initializing"}:
                return False, "stop command ran but pod still %s/%s" % (st, rt)
        except json.JSONDecodeError:
            pass
    return True, "stop command ok (status not re-checked)"

def safe_snapshot(item, classification):
    started = parse_iso(item.get("startedAt"))
    return {
        "id": item.get("id"),
        "name": item.get("name"),
        "status": item.get("status"),
        "desiredStatus": item.get("desiredStatus") or None,
        "runtimeStatus": item.get("runtimeStatus") or None,
        "startedAt": item.get("startedAt"),
        "startedAtHkt": fmt_hkt(started),
        "cost": item.get("cost"),
        "gpu": item.get("gpu"),
        "gpuCount": item.get("gpuCount"),
        "dataCenterId": item.get("dataCenterId"),
        "volumeIds": list(item.get("volumeIds") or []),
        "classification": classification,
        "running": is_running(item),
    }

def label(item):
    return "%s（%s，%s，%s）" % (
        item.get("name") or "unnamed",
        item.get("id") or "?",
        describe_gpu(item),
        fmt_cost(item),
    )

def main():
    in_path = sys.argv[1]
    out_path = sys.argv[2]
    prev = {}
    try:
        raw = pathlib.Path(in_path).read_text()
        if raw.strip():
            prev = json.loads(raw) or {}
    except Exception:
        prev = {}
    now = now_utc()
    now_hkt = fmt_hkt(now)
    result = {
        "ok": True,
        "notify": False,
        "report": "",
        "source": None,
        "state": {
            "lastRunAt": now.isoformat(),
            "lastRunHkt": now_hkt,
            "source": None,
            "pods": [],
            "notifiedLongRunning": {},
            "lastActions": [],
        },
        "error": None,
    }
    prev_notes = prev.get("notifiedLongRunning") if isinstance(prev, dict) else {}
    if not isinstance(prev_notes, dict):
        prev_notes = {}

    items = []
    source = None
    last_err = None
    for attempt in range(2):
        try:
            key = load_key()
            items = [normalize_v2(p) for p in fetch_v2(key)]
            source = "v2"
            last_err = None
            break
        except Exception as e:
            last_err = e
            try:
                items = fetch_runpodctl_all()
                source = "runpodctl-fallback"
                last_err = None
                break
            except Exception as e2:
                last_err = Exception("%s / %s" % (e, e2))
                if attempt == 0:
                    import time
                    time.sleep(45)
    if last_err is not None:
        result["ok"] = False
        result["notify"] = True
        result["error"] = scrub(str(last_err))[:400]
        result["report"] = (
            "Runpod 慳錢巡查（%s）：無法列出 pods（%s）。沒有停機或改 volume。請檢查 runpodctl／API。"
            % (now_hkt, result["error"])
        )
        pathlib.Path(out_path).write_text(json.dumps(result, ensure_ascii=False))
        return

    result["source"] = source
    result["state"]["source"] = source

    reports = []
    actions = []

    _keepers, duplicate_stops = duplicate_running_stop_plan(items)
    duplicate_stop_ids = set()
    for extra in duplicate_stops:
        pid = extra.get("id")
        if not pid or pid in STRAY_IDS:
            # Stray cards are handled by the classify==stray Stop path, never started here.
            continue
        ok_stop, detail = stop_pod(pid)
        if ok_stop:
            duplicate_stop_ids.add(pid)
        keeper = None
        for cand in _keepers:
            if gpu_class_key(cand) == gpu_class_key(extra):
                keeper = cand
                break
        actions.append({
            "id": pid,
            "name": extra.get("name"),
            "kind": "duplicate_running_stop",
            "stopped": ok_stop,
            "detail": scrub(detail),
            "keptId": (keeper or {}).get("id"),
            "startedAtHkt": fmt_hkt(parse_iso(extra.get("startedAt"))),
        })
        if ok_stop:
            reports.append(
                "發現同類顯示卡同時開咗超過 1 張，已即時 Stop 多餘嘅 %s（保留 %s）。沒有 Terminate，Volume %s 保留。"
                % (label(extra), label(keeper) if keeper else "一張", VOLUME_ID)
            )
        else:
            reports.append(
                "發現同類顯示卡同時開咗超過 1 張，嘗試 Stop 多餘嘅 %s 失敗：%s。Volume %s 未動。"
                % (label(extra), scrub(detail), VOLUME_ID)
            )

    for item in items:
        running = is_running(item)
        needs = (not item.get("dataCenterId") or not item.get("volumeIds")) and (
            running or bool(NAME_RE.match(item.get("name") or ""))
        )
        if running or needs:
            enrich_from_get(item)
        kind = classify(item)
        snap = safe_snapshot(item, kind)
        result["state"]["pods"].append(snap)
        if item.get("id") in duplicate_stop_ids:
            continue
        if not running:
            continue

        started = parse_iso(item.get("startedAt"))
        up_ms = ms_ago(started, now)
        if up_ms is None and item.get("uptimeInSeconds") is not None:
            try:
                up_ms = int(float(item["uptimeInSeconds"]) * 1000)
            except (TypeError, ValueError):
                up_ms = None
        idle_ms = compute_idle_ms(item.get("cost"))
        note_key = "%s|%s" % (item.get("id"), item.get("startedAt") or "")

        if kind in {"stray", "unexpected"}:
            ok_stop, detail = stop_pod(item["id"])
            actions.append({
                "id": item.get("id"),
                "name": item.get("name"),
                "kind": kind,
                "stopped": ok_stop,
                "detail": scrub(detail),
                "startedAtHkt": fmt_hkt(started),
            })
            if ok_stop:
                reports.append(
                    "發現%s %s 正在運行%s，已 Stop（沒有 Terminate）。"
                    % (
                        "未預期 pod" if kind == "unexpected" else " stray pod",
                        label(item),
                        ("，由 %s 起" % fmt_hkt(started)) if started else "",
                    )
                )
            else:
                reports.append(
                    "發現%s %s 正在運行，嘗試 Stop 失敗：%s。請手動確認。"
                    % (
                        "未預期 pod" if kind == "unexpected" else " stray pod",
                        label(item),
                        scrub(detail),
                    )
                )
            continue

        boot = is_booting(item)
        if (not boot) and up_ms is not None and up_ms < BOOT_GRACE_MS:
            logs_preview = recent_logs(item["id"])
            if not logs_preview.get("ok") or logs_preview.get("lastContainerMsAgo") is None:
                boot = True
            elif logs_preview.get("bootish") and not (
                logs_preview.get("chatJob") or logs_preview.get("imageJob")
            ):
                boot = True
        if boot:
            actions.append({
                "id": item.get("id"),
                "name": item.get("name"),
                "kind": "allowed_booting",
                "stopped": False,
                "uptimeMs": up_ms,
            })
            continue

        logs = recent_logs(item["id"])
        if not logs.get("ok"):
            if should_blind_log_stop(False, up_ms):
                ok_stop, detail = stop_pod(item["id"])
                actions.append({
                    "id": item.get("id"),
                    "name": item.get("name"),
                    "kind": "blind_log_timeout_stop",
                    "stopped": ok_stop,
                    "error": logs.get("error"),
                    "detail": scrub(detail),
                    "uptimeMs": up_ms,
                    "ttlMs": BLIND_LOG_TTL_MS,
                })
                if ok_stop:
                    reports.append(
                        "%s 已運行 %s，讀唔到近期日誌（%s），已套用 35 分鐘盲測上限並 Stop（沒有 Terminate）。Volume %s 保留。"
                        % (label(item), fmt_dur(up_ms), scrub(logs.get("error")), VOLUME_ID)
                    )
                else:
                    reports.append(
                        "%s 已運行 %s，讀唔到近期日誌（%s），已超過 35 分鐘盲測上限但 Stop 失敗：%s。Volume %s 未動。"
                        % (label(item), fmt_dur(up_ms), scrub(logs.get("error")), scrub(detail), VOLUME_ID)
                    )
                continue
            actions.append({
                "id": item.get("id"),
                "name": item.get("name"),
                "kind": "allowed_logs_failed",
                "stopped": False,
                "error": logs.get("error"),
                "uptimeMs": up_ms,
            })
            if up_ms is not None and up_ms >= 60 * 60 * 1000:
                if note_key not in prev_notes:
                    reports.append(
                        "%s 仍在運行（已 %s），但讀唔到近期日誌（%s），所以冇自動停機。Volume %s 保留。"
                        % (label(item), fmt_dur(up_ms), scrub(logs.get("error")), VOLUME_ID)
                    )
                    result["state"]["notifiedLongRunning"][note_key] = now.isoformat()
                else:
                    result["state"]["notifiedLongRunning"][note_key] = prev_notes[note_key]
            continue

        last_app = logs.get("lastContainerMsAgo")
        if last_app is None:
            last_app = logs.get("lastAnyMsAgo")
        image_hold = bool(logs.get("imageJob")) and (
            last_app is None or last_app <= IMAGE_HOLD_MS
        )
        active = False
        if last_app is not None and last_app <= NO_ACTIVITY_MS:
            active = True
        if image_hold:
            active = True
        if logs.get("chatJob") and last_app is not None and last_app <= NO_ACTIVITY_MS:
            active = True

        if active:
            actions.append({
                "id": item.get("id"),
                "name": item.get("name"),
                "kind": "allowed_active",
                "stopped": False,
                "uptimeMs": up_ms,
                "lastAppMsAgo": last_app,
            })
            if up_ms is not None and up_ms >= UNUSUAL_MS:
                if note_key not in prev_notes:
                    reports.append(
                        "%s 已運行 %s（由 %s 起），日誌仍顯示使用中，因此冇停機。Volume %s 保留。如果唔係你喺度用，話我知。"
                        % (
                            label(item),
                            fmt_dur(up_ms),
                            fmt_hkt(started) or "未知時間",
                            VOLUME_ID,
                        )
                    )
                    result["state"]["notifiedLongRunning"][note_key] = now.isoformat()
                else:
                    result["state"]["notifiedLongRunning"][note_key] = prev_notes[note_key]
            continue

        if up_ms is not None and up_ms < max(idle_ms, NO_ACTIVITY_MS) and up_ms < BOOT_GRACE_MS + idle_ms:
            actions.append({
                "id": item.get("id"),
                "name": item.get("name"),
                "kind": "allowed_within_window",
                "stopped": False,
                "uptimeMs": up_ms,
                "idleMs": idle_ms,
            })
            continue

        ok_stop, detail = stop_pod(item["id"])
        actions.append({
            "id": item.get("id"),
            "name": item.get("name"),
            "kind": "allowed_idle_stop",
            "stopped": ok_stop,
            "detail": scrub(detail),
            "uptimeMs": up_ms,
            "idleMs": idle_ms,
            "lastAppMsAgo": last_app,
        })
        if ok_stop:
            reports.append(
                "%s 已運行 %s，超過價格比例閒置窗（%s）且近日無活動，判斷自動停機失效，已 Stop（沒有 Terminate）。"
                % (label(item), fmt_dur(up_ms), fmt_idle(idle_ms))
            )
        else:
            reports.append(
                "%s 已運行 %s，近日無活動，但 Stop 失敗：%s。Volume %s 未動。"
                % (label(item), fmt_dur(up_ms), scrub(detail), VOLUME_ID)
            )

    result["state"]["lastActions"] = actions
    if reports:
        result["notify"] = True
        body = " ".join(reports)
        result["report"] = (
            "Runpod 慳錢巡查（%s）：%s Network volume %s 保留，live Nook 無改動。"
            % (now_hkt, body, VOLUME_ID)
        )

    pathlib.Path(out_path).write_text(json.dumps(result, ensure_ascii=False))

if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        msg = scrub(str(e))[:400]
        now = now_utc()
        payload = {
            "ok": False,
            "notify": True,
            "report": "Runpod 慳錢巡查（%s）出錯：%s。沒有改 volume，亦無確定停機。" % (fmt_hkt(now), msg),
            "error": msg,
            "state": None,
        }
        out_path = sys.argv[2] if len(sys.argv) > 2 else "/tmp/runpod-spend-patrol-out.json"
        pathlib.Path(out_path).write_text(json.dumps(payload, ensure_ascii=False))

