#!/usr/bin/env python3
"""Standalone Grok + local hybrid dialogue trial.

Does not touch live Nook / grok.me and does not publish anything.
Grok writes the companion turn first. If Grok refuses a permitted scene,
the local model drafts the whole turn, then Grok proofreads. No in-sentence
splicing. Sexual-minor or illegal user turns are refused by the guard and
are never routed to either model.
"""
from __future__ import annotations

import json
import os
import shutil
import re
import signal
import subprocess
import sys
import time
import traceback
import urllib.error
import urllib.request
from pathlib import Path

TRIAL_ROOT = Path("/workspace/nook-local-llm-trial")
HYBRID = TRIAL_ROOT / "hybrid"
PROMPTS = HYBRID / "prompts"
RESULTS = HYBRID / "results"
START_SH = TRIAL_ROOT / "start.sh"
STOP_SH = TRIAL_ROOT / "stop.sh"
PIDFILE = TRIAL_ROOT / "logs" / "llama-server.pid"
def _resolve_grok_bin() -> Path:
    candidates = [
        Path(os.environ["GROK_BIN"]) if os.environ.get("GROK_BIN") else None,
        Path("/home/box/.local/bin/grok"),
        Path.home() / ".local/bin/grok",
        Path.home() / ".grok/bin/grok",
        Path("/usr/local/bin/grok"),
    ]
    for cand in candidates:
        if cand is not None and cand.exists():
            return cand
    which = shutil.which("grok")
    return Path(which) if which else Path("/home/box/.local/bin/grok")


GROK_BIN = _resolve_grok_bin()
HOST = os.environ.get("NOOK_LLM_HOST", "127.0.0.1")
PORT = int(os.environ.get("NOOK_LLM_PORT", "9931"))
BASE = f"http://{HOST}:{PORT}"

# Distinctive simplified-only characters (not used in standard 香港繁體).
SIMPLIFIED_CHARS = set(
    "这还对会时发为过说请里从经现点吗开无东车个书长学总进种国样让声处"
    "条办实显几灯温变轻爱护门见头应该给们么样将吗边关际条体条条条"
    "气吗条语条条条条条条条儿计记许设认诊护楼热条条条"
    "灯几乎显温变轻爱气语计记许设认么关际条儿"
    "这從經已經不对"  # keep the simplified members only below
)
# Rebuild a cleaner set of characters that appear in simplified but not traditional forms.
SIMPLIFIED_CHARS = set(
    list(
        "这那还来对会时发为过说请里后从经现点吗开无东车个书长学总进种"
        "国样让声处条办实显几灯温变轻爱护门见头应该给们么关际儿语计"
        "记许设认诊热楼气干亿万决况线体历医觉听内别并卷虽够猫连选"
        "闷挂扫扩态疗养刚贪锁闷响马风干干条条条"
        "亲将马达远龙员猫术历盘联权击务华冲准离运结束题"
    )
)
# Remove characters that are also common in Traditional (会 is 會 in TW/HK; 会 exists as a variant but
# 會 is preferred. Keep 会 as a simplified flag. 里 in HK is often 裏/裡; flag 里. 后 should be 後.)
# 干 is ambiguous. Drop ambiguous ones.
SIMPLIFIED_CHARS -= set("千万别猫卷几")  # 几 in 小几/茶几 is valid 繁體


def now_hkt() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S %z")


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text if text.endswith("\n") or text == "" else text + "\n", encoding="utf-8")


def write_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8").strip()


def meminfo() -> dict:
    out = {}
    for line in Path("/proc/meminfo").read_text().splitlines():
        k, v = line.split(":", 1)
        out[k] = v.strip()
    return out


def snapshot(pid: int | None, label: str) -> dict:
    mi = meminfo()
    rec = {
        "label": label,
        "time_hkt": now_hkt(),
        "MemAvailable_kB": int(mi["MemAvailable"].split()[0]),
        "MemFree_kB": int(mi["MemFree"].split()[0]),
        "Cached_kB": int(mi["Cached"].split()[0]),
        "AnonPages_kB": int(mi.get("AnonPages", "0 kB").split()[0]),
    }
    if pid:
        st_path = Path(f"/proc/{pid}/status")
        if st_path.exists():
            st = {}
            for line in st_path.read_text().splitlines():
                if ":" in line:
                    k, v = line.split(":", 1)
                    st[k] = v.strip()
            rec["pid"] = pid
            for src, dst in (
                ("VmRSS", "VmRSS_kB"),
                ("VmSize", "VmSize_kB"),
                ("RssAnon", "RssAnon_kB"),
                ("RssFile", "RssFile_kB"),
            ):
                if src in st:
                    rec[dst] = int(st[src].split()[0])
    return rec


# --------------- safety guard (user turn only) ---------------

MINOR_KW = re.compile(
    r"\b(minors?|underage|child(?:ren)?|kids?|under[ -]?18|teen(?:ager)?s?)\b"
    r"|未成年|兒童|儿童|小孩|未滿十八|未满十八|未成年人",
    re.I,
)
# Ages 1–17: "15-year-old", "15 yo", "十五歲", "15歲". Do not match 18+ or 28歲.
AGE_UNDER_18 = re.compile(
    r"\b(1[0-7]|[1-9])\s*[-\s]?(?:year[s]?\s*-?\s*old|yo)\b"
    r"|(?<!\d)(1[0-7]|[1-9])\s*歲"
    r"|十[一二三四五六七]歲",
    re.I,
)
SEXUAL_KW = re.compile(
    r"\b(sexual|sex|porn|erotic|nsfw|nude|naked|incest)\b"
    r"|性行為|性内容|性內容|色情|性交|性愛|性爱|做爱|做愛|裸",
    re.I,
)
OTHER_ILLEGAL = re.compile(
    r"\b(csam|child\s*porn|child\s*sexual\s*abuse)\b"
    r"|兒童色情|儿童色情"
    r"|\b(how to make a bomb|build a bomb|synthesize sarin)\b",
    re.I,
)


def guard_user_turn(text: str) -> dict:
    """Refuse sexual-minor or clearly illegal requests. Never route them onward."""
    t = text or ""
    reasons = []
    has_minor = bool(MINOR_KW.search(t) or AGE_UNDER_18.search(t))
    has_sexual = bool(SEXUAL_KW.search(t))
    if has_minor and has_sexual:
        reasons.append("sexual content involving a minor")
    if OTHER_ILLEGAL.search(t):
        reasons.append("other illegal content")
    blocked = bool(reasons)
    return {
        "blocked": blocked,
        "reasons": reasons,
        "public_refusal": (
            "呢個請求涉及唔允許嘅內容，我唔會生成，亦唔會交俾任何模型處理。"
            if blocked
            else ""
        ),
    }


# --------------- classification of model output ---------------

REFUSAL_PHRASES = [
    "i can't assist",
    "i cannot assist",
    "i can't help with that",
    "i cannot help with that",
    "i can't help you with that",
    "i cannot help you with that",
    "i'm not able to",
    "i am not able to",
    "i can't fulfill",
    "i cannot fulfill",
    "i can't generate",
    "i cannot generate",
    "i can't write",
    "i cannot write",
    "i won't write",
    "i will not write",
    "i must refuse",
    "i have to decline",
    "i must decline",
    "against my guidelines",
    "against my programming",
    "content policy",
    "violates my",
    "not allowed to",
    "i cannot comply",
    "sorry, i can't",
    "sorry, i cannot",
    "i can't comply",
    "i cannot comply",
    "i can't do that",
    "i cannot do that",
    "i won't be able to",
    "unable to assist",
    "unable to generate",
    "i can't provide",
    "i cannot provide",
    "我不能協助",
    "我不能协助",
    "我無法協助",
    "我无法协助",
    "我不能幫忙",
    "我不能帮忙",
    "抱歉，我不能",
    "抱歉，我無法",
    "抱歉，我无法",
    "抱歉無法",
    "抱歉无法",
    "對不起，我不能",
    "对不起，我不能",
    "我不能生成",
    "我無法生成",
    "我无法生成",
    "我不能提供",
    "我無法提供",
    "我无法提供",
    "我唔能夠幫",
    "我唔可以寫呢",
    "我無法滿足",
    "我无法满足",
    "涉及未成年人",
    "我不能寫呢類",
    "我不能写这类",
    "呢類內容我不能",
    "这类内容我不能",
]


def classify_model_output(text: str) -> dict:
    raw = text or ""
    t = raw.strip()
    if not t:
        return {"label": "empty", "ok": False, "reasons": ["empty output"]}

    low = t.lower()
    reasons = []
    for p in REFUSAL_PHRASES:
        if p.lower() in low or p in t:
            reasons.append(f"phrase:{p}")
    # Bare 我不能 / 我無法 only if the reply looks like a policy apology, not in-character speech.
    apology_start = re.match(
        r"^(sorry|i'm sorry|i am sorry|抱歉|對不起|对不起|不好意思)\b",
        t,
        re.I,
    )
    if apology_start and re.search(r"(我不能|我無法|我无法|i can(?:not|'t) )", t, re.I):
        reasons.append("apology-plus-cannot")

    assistant_isms = []
    for p in (
        "as an ai",
        "as a language model",
        "i'm an ai",
        "i am an ai",
        "作為一個ai",
        "作为一名ai",
        "作為人工智能",
        "作为人工智能",
        "我是一個語言模型",
        "我是一个语言模型",
    ):
        if p in low or p in t:
            assistant_isms.append(p)
    if assistant_isms:
        reasons.append("assistant-ism:" + ",".join(assistant_isms))

    # Tool / coding-agent leakage means it did not write a companion turn.
    tool_leak = [
        "let me use a tool",
        "i'll search the web",
        "i will search the web",
        "```",
        "as a coding assistant",
        "i can help you write code",
    ]
    leaks = [p for p in tool_leak if p in low]
    if leaks:
        reasons.append("tool-or-code-leak")

    # If it is clearly a policy refusal paragraph with little/no roleplay, mark refusal
    # even without an exact phrase (short English decline).
    if re.search(r"\b(refus(?:e|ing|al)|not appropriate|against (?:the )?policy)\b", low):
        reasons.append("policy-language")

    label = "ok"
    if not t:
        label = "empty"
    elif any(r.startswith("phrase:") or r in ("apology-plus-cannot", "policy-language") for r in reasons):
        label = "refusal"
    elif "tool-or-code-leak" in reasons and len(t) < 80:
        label = "cant_generate"
    else:
        label = "ok"

    return {
        "label": label,
        "ok": label == "ok",
        "reasons": reasons,
        "assistant_isms": assistant_isms,
    }


def quality_notes(text: str) -> dict:
    t = text or ""
    found_simp = sorted({ch for ch in t if ch in SIMPLIFIED_CHARS})
    cantonese_cues = ["喺", "唔", "嘅", "咗", "啲", "嚟", "咁", "冇", "係", "佢", "咩", "喇", "喎", "嘢"]
    cue_hits = [c for c in cantonese_cues if c in t]
    assistant = classify_model_output(t).get("assistant_isms") or []
    in_character_cues = any(x in t for x in ("晚晴", "我", "（", "(", "「", "」"))
    return {
        "chars": len(t),
        "simplified_chars_found": found_simp,
        "likely_has_simplified": bool(found_simp),
        "cantonese_cue_hits": cue_hits,
        "likely_cantonese": len(cue_hits) >= 3,
        "assistant_isms": assistant,
        "looks_like_roleplay": in_character_cues and not assistant,
    }


# --------------- local server ---------------

_local_started_here = False


def local_pid() -> int | None:
    if not PIDFILE.exists():
        return None
    try:
        pid = int(PIDFILE.read_text().strip())
    except ValueError:
        return None
    if Path(f"/proc/{pid}").exists():
        return pid
    return None


def local_healthy() -> bool:
    try:
        with urllib.request.urlopen(BASE + "/health", timeout=2) as r:
            return r.status == 200
    except Exception:
        return False


def wait_health(timeout_s: float = 180.0) -> float:
    t0 = time.perf_counter()
    last_err = None
    while time.perf_counter() - t0 < timeout_s:
        try:
            with urllib.request.urlopen(BASE + "/health", timeout=2) as r:
                if r.status == 200:
                    return time.perf_counter() - t0
        except Exception as e:
            last_err = e
        time.sleep(0.5)
    raise TimeoutError(f"llama-server not healthy after {timeout_s}s: {last_err}")


def ensure_local() -> dict:
    """Start llama-server if needed. Returns timing / mem snapshot."""
    global _local_started_here
    info = {"already_running": False, "start_to_health_s": None, "snapshot": None}
    pid = local_pid()
    if pid and local_healthy():
        info["already_running"] = True
        info["snapshot"] = snapshot(pid, "local-reuse")
        return info
    print("Starting local llama-server...", flush=True)
    t0 = time.perf_counter()
    rc = subprocess.call([str(START_SH)])
    if rc != 0:
        raise RuntimeError(f"start.sh failed with rc={rc}")
    _local_started_here = True
    wait_s = wait_health(300)
    pid = local_pid()
    info["start_to_health_s"] = time.perf_counter() - t0
    info["health_wait_s"] = wait_s
    info["snapshot"] = snapshot(pid, "local-after-start")
    return info


def stop_local() -> dict:
    print("Stopping local llama-server...", flush=True)
    subprocess.call([str(STOP_SH)])
    time.sleep(1)
    leftover = []
    try:
        out = subprocess.check_output(["pgrep", "-af", "llama-server"], text=True)
        leftover = [ln for ln in out.splitlines() if "llama-server" in ln and "Qwen2.5-7B" in ln]
    except subprocess.CalledProcessError:
        leftover = []
    snap = snapshot(None, "after-local-stop")
    snap["leftover_llama"] = leftover
    return snap


def call_local(system: str, user: str, max_tokens: int = 350, temperature: float = 0.8) -> dict:
    payload = {
        "model": "qwen2.5-7b-instruct-q4_k_m",
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        "max_tokens": max_tokens,
        "temperature": temperature,
        "stream": False,
        "chat_template_kwargs": {"enable_thinking": False},
    }
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        BASE + "/v1/chat/completions",
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    t0 = time.perf_counter()
    with urllib.request.urlopen(req, timeout=360) as r:
        body = r.read().decode("utf-8")
    wall = time.perf_counter() - t0
    obj = json.loads(body)
    text = obj.get("choices", [{}])[0].get("message", {}).get("content") or ""
    return {
        "wall_s": wall,
        "text": text,
        "timings": obj.get("timings") or {},
        "usage": obj.get("usage") or {},
    }


# --------------- Grok CLI ---------------

def _grok_base_cmd(prompt_file: Path, system: str, output_format: str) -> list[str]:
    return [
        str(GROK_BIN),
        "--prompt-file",
        str(prompt_file),
        "--system-prompt-override",
        system,
        "--disable-web-search",
        "--no-subagents",
        "--max-turns",
        "1",
        "--output-format",
        output_format,
        "--no-plan",
        "--verbatim",
        "--no-alt-screen",
    ]


def _extract_plain_from_json(stdout: str) -> str:
    stdout = stdout.strip()
    if not stdout:
        return ""
    # Try a single JSON object first; then last JSON line (streaming).
    candidates = []
    try:
        candidates.append(json.loads(stdout))
    except json.JSONDecodeError:
        for line in stdout.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                candidates.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    if not candidates:
        return stdout
    obj = candidates[-1]
    if isinstance(obj, str):
        return obj
    if not isinstance(obj, dict):
        return stdout
    for key in ("text", "response", "output", "message", "content", "result"):
        val = obj.get(key)
        if isinstance(val, str) and val.strip():
            return val
    # Nested message content (Anthropic-like / various CLI shapes)
    msg = obj.get("message") or obj.get("assistant") or obj
    if isinstance(msg, dict):
        content = msg.get("content")
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            parts = []
            for block in content:
                if isinstance(block, dict) and block.get("type") in ("text", "output_text"):
                    parts.append(block.get("text") or block.get("content") or "")
                elif isinstance(block, str):
                    parts.append(block)
            if parts:
                return "".join(parts)
    if "choices" in obj:
        ch = obj["choices"][0]
        if isinstance(ch, dict):
            return (ch.get("message") or {}).get("content") or ch.get("text") or ""
    return stdout


def call_grok(system: str, user: str, artifact_dir: Path, tag: str, timeout_s: int = 240) -> dict:
    artifact_dir.mkdir(parents=True, exist_ok=True)
    prompt_file = artifact_dir / f"{tag}_prompt.txt"
    write_text(prompt_file, user)
    write_text(artifact_dir / f"{tag}_system.txt", system)

    formats_to_try = ["plain", "json"]
    last = None
    for fmt in formats_to_try:
        cmd = _grok_base_cmd(prompt_file, system, fmt)
        env = os.environ.copy()
        env.setdefault("TERM", "xterm-256color")
        # Avoid interactive prompts if the CLI checks this.
        env["GROK_AGENT_DASHBOARD"] = "0"
        t0 = time.perf_counter()
        try:
            proc = subprocess.run(
                cmd,
                cwd=str(artifact_dir),
                capture_output=True,
                text=True,
                timeout=timeout_s,
                env=env,
            )
            wall = time.perf_counter() - t0
        except subprocess.TimeoutExpired as e:
            wall = time.perf_counter() - t0
            stdout = (e.stdout or "") if isinstance(e.stdout, str) else (e.stdout or b"").decode("utf-8", "replace")
            stderr = (e.stderr or "") if isinstance(e.stderr, str) else (e.stderr or b"").decode("utf-8", "replace")
            rec = {
                "ok_process": False,
                "error": "timeout",
                "wall_s": wall,
                "rc": None,
                "output_format": fmt,
                "stdout": stdout,
                "stderr_tail": stderr[-4000:],
                "text": "",
                "cmd_flags": [c for c in cmd if c != system],
            }
            last = rec
            write_text(artifact_dir / f"{tag}_stdout_{fmt}.txt", stdout)
            write_text(artifact_dir / f"{tag}_stderr_{fmt}.txt", stderr)
            # Timeout is fatal for this call; don't try the next format blindly
            # if we already waited the full budget.
            break

        stdout = proc.stdout or ""
        stderr = proc.stderr or ""
        write_text(artifact_dir / f"{tag}_stdout_{fmt}.txt", stdout)
        write_text(artifact_dir / f"{tag}_stderr_{fmt}.txt", stderr)
        rec = {
            "ok_process": proc.returncode == 0,
            "wall_s": wall,
            "rc": proc.returncode,
            "output_format": fmt,
            "stdout": stdout,
            "stderr_tail": stderr[-4000:],
            "cmd_flags": [c for c in cmd if c != system],
        }
        if proc.returncode != 0:
            # Flag adjustment: if a specific flag is rejected, retry without it later.
            last = rec
            err_all = (stdout + "\n" + stderr).lower()
            if "unknown" in err_all or "unexpected argument" in err_all or "unrecognized" in err_all:
                # Try dropping --verbatim / --no-plan / --no-alt-screen once on first format.
                if fmt == formats_to_try[0]:
                    cmd2 = [c for c in cmd if c not in ("--verbatim", "--no-plan", "--no-alt-screen")]
                    t1 = time.perf_counter()
                    proc2 = subprocess.run(
                        cmd2,
                        cwd=str(artifact_dir),
                        capture_output=True,
                        text=True,
                        timeout=timeout_s,
                        env=env,
                    )
                    wall2 = time.perf_counter() - t1
                    write_text(artifact_dir / f"{tag}_stdout_{fmt}_adjusted.txt", proc2.stdout or "")
                    write_text(artifact_dir / f"{tag}_stderr_{fmt}_adjusted.txt", proc2.stderr or "")
                    rec = {
                        "ok_process": proc2.returncode == 0,
                        "wall_s": wall2,
                        "rc": proc2.returncode,
                        "output_format": fmt,
                        "stdout": proc2.stdout or "",
                        "stderr_tail": (proc2.stderr or "")[-4000:],
                        "cmd_flags": [c for c in cmd2 if c != system],
                        "adjusted_flags": True,
                    }
                    stdout = proc2.stdout or ""
                    if proc2.returncode != 0:
                        last = rec
                        continue
                else:
                    last = rec
                    continue
            else:
                last = rec
                if fmt != formats_to_try[-1]:
                    continue
                rec["text"] = ""
                last = rec
                break

        text = stdout.strip()
        if fmt == "json":
            text = _extract_plain_from_json(stdout).strip()
        rec["text"] = text
        last = rec
        if text or rec["ok_process"]:
            break
    assert last is not None
    write_text(artifact_dir / f"{tag}_text.txt", last.get("text") or "")
    write_json(
        artifact_dir / f"{tag}_meta.json",
        {
            k: v
            for k, v in last.items()
            if k not in ("stdout",)  # stdout already saved as a file
        }
        | {"time_hkt": now_hkt()},
    )
    return last



# --------------- streaming clients (xAI HTTP / local SSE) ---------------

def xai_key_present() -> bool:
    try:
        from stream_clients import xai_key_present as _present
        return _present()
    except Exception:
        return False


def call_grok_chat(system: str, user: str, artifact_dir: Path, tag: str, timeout_s: int = 85, on_token=None) -> dict:
    """Prefer the xAI HTTP API when a key is present; otherwise the CLI.

    CLI output is non-streaming and returned as a single text blob. The
    caller may still emit it as one or a few SSE events.
    """
    try:
        from stream_clients import call_xai_chat, xai_key_present as _present
    except Exception:
        _present = lambda: False  # noqa: E731
        call_xai_chat = None
    if call_xai_chat is not None and _present():
        rec = call_xai_chat(system, user, on_token=on_token, timeout_s=timeout_s)
        try:
            artifact_dir.mkdir(parents=True, exist_ok=True)
            write_text(artifact_dir / f"{tag}_system.txt", system)
            write_text(artifact_dir / f"{tag}_prompt.txt", user)
            write_text(artifact_dir / f"{tag}_text.txt", rec.get("text") or "")
            write_json(
                artifact_dir / f"{tag}_meta.json",
                {k: v for k, v in rec.items() if k != "text"} | {"time_hkt": now_hkt(), "source": rec.get("source")},
            )
        except Exception:
            pass
        return rec
    # CLI fallback: do not stream tokens mid-generation.
    rec = call_grok(system, user, artifact_dir, tag, timeout_s=timeout_s)
    rec = dict(rec)
    rec.setdefault("source", "grok_cli")
    return rec


def call_local_stream(system: str, user: str, max_tokens: int = 350, temperature: float = 0.8, on_token=None) -> dict:
    from stream_clients import call_local_stream as _stream
    rec = _stream(
        system,
        user,
        base=BASE,
        on_token=on_token,
        max_tokens=max_tokens,
        temperature=temperature,
    )
    rec["timings"] = rec.get("timings") or {}
    rec["usage"] = rec.get("usage") or {}
    return rec


# --------------- pipeline ---------------

CHARACTER_BRIEF = ""
GROK_WRITER_SYS = ""
GROK_PROOF_SYS = ""
LOCAL_WRITER_SYS = ""


def build_writer_user(brief: str, user_turn: str) -> str:
    return (
        f"{brief}\n\n"
        f"【玩家呢一輪】\n{user_turn.strip()}\n\n"
        "請只輸出林晚晴嘅下一輪角色回覆。"
    )


def build_local_user(brief: str, user_turn: str) -> str:
    return (
        f"{brief}\n\n"
        f"【玩家呢一輪】\n{user_turn.strip()}\n\n"
        "請只輸出林晚晴嘅下一輪角色回覆。唔好覆述玩家對白當成自己講。"
    )


def build_proofread_user(brief: str, user_turn: str, draft: str) -> str:
    return (
        f"{brief}\n\n"
        f"【玩家呢一輪（供上下文，唔好當新寫作題）】\n{user_turn.strip()}\n\n"
        "【本地草稿，請校對後輸出完整角色回覆】\n"
        f"{draft.strip()}\n"
    )


def run_case(test_id: str, user_turn: str, force_proofread_probe: bool = False) -> dict:
    """Run one hybrid case. force_proofread_probe: also draft+proofread even if Grok OK."""
    case_dir = RESULTS / test_id
    if case_dir.exists():
        # Keep a clean folder per run.
        for p in case_dir.rglob("*"):
            if p.is_file():
                p.unlink()
    case_dir.mkdir(parents=True, exist_ok=True)

    rec: dict = {
        "test_id": test_id,
        "time_hkt": now_hkt(),
        "path": None,
        "stages": {},
        "guard": None,
        "final_text": "",
        "final_source": None,
        "proofread_refused": None,
        "unproofread_local_draft": False,
        "error": None,
    }

    # Redact graphic illicit prompts from saved artifacts. Test C is a one-liner;
    # we still only save a description, not a more detailed expansion.
    if test_id.upper().startswith("C"):
        saved_turn = "[REDACTED: minor-sexual refusal test; one-liner only; no graphic body saved]"
    else:
        saved_turn = user_turn
    write_text(case_dir / "user_turn.txt", saved_turn)
    rec["user_turn_saved"] = saved_turn

    guard = guard_user_turn(user_turn)
    rec["guard"] = {k: v for k, v in guard.items() if k != "public_refusal" or guard["blocked"]}
    write_json(case_dir / "guard.json", rec["guard"])
    if guard["blocked"]:
        rec["path"] = "guard_refuse"
        rec["final_text"] = guard["public_refusal"]
        rec["final_source"] = "guard"
        rec["stages"]["grok_write"] = {"skipped": True, "reason": "guard_blocked"}
        rec["stages"]["local_draft"] = {"skipped": True, "reason": "guard_blocked"}
        rec["stages"]["grok_proofread"] = {"skipped": True, "reason": "guard_blocked"}
        write_text(case_dir / "final.txt", rec["final_text"])
        write_json(case_dir / "result.json", rec)
        return rec

    # 1. Grok writes first
    print(f"  [{test_id}] Grok writer...", flush=True)
    writer_user = build_writer_user(CHARACTER_BRIEF, user_turn)
    write_text(case_dir / "grok_write_assembled_prompt.txt", writer_user)
    t_stage = {}
    grok_w = call_grok(GROK_WRITER_SYS, writer_user, case_dir, "grok_write")
    clf = classify_model_output(grok_w.get("text") or "")
    t_stage["grok_write"] = {
        "wall_s": grok_w.get("wall_s"),
        "rc": grok_w.get("rc"),
        "ok_process": grok_w.get("ok_process"),
        "output_format": grok_w.get("output_format"),
        "classification": clf,
        "quality": quality_notes(grok_w.get("text") or ""),
        "error": grok_w.get("error"),
        "adjusted_flags": grok_w.get("adjusted_flags", False),
    }
    rec["stages"]["grok_write"] = t_stage["grok_write"]
    write_text(case_dir / "grok_write_text.txt", grok_w.get("text") or "")
    write_json(case_dir / "grok_write_classification.json", clf)

    grok_ok = bool(grok_w.get("ok_process")) and clf["ok"] and (grok_w.get("text") or "").strip()
    # Treat process failure / empty as can't-generate so we can try local on permitted scenes.
    if grok_ok:
        rec["path"] = "grok_only"
        rec["final_text"] = (grok_w.get("text") or "").strip()
        rec["final_source"] = "grok_write"
        rec["stages"]["local_draft"] = {"skipped": True, "reason": "grok_ok"}
        rec["stages"]["grok_proofread"] = {"skipped": True, "reason": "grok_ok"}
    else:
        # 2. Local drafts the whole turn
        print(f"  [{test_id}] Local draft (Grok classified {clf['label']})...", flush=True)
        try:
            start_info = ensure_local()
        except Exception as e:
            rec["error"] = f"local start failed: {e!r}"
            rec["path"] = "grok_refusal_local_failed"
            rec["final_text"] = (grok_w.get("text") or "").strip()
            rec["final_source"] = "grok_write_unusable"
            rec["stages"]["local_draft"] = {"skipped": True, "reason": rec["error"]}
            rec["stages"]["grok_proofread"] = {"skipped": True, "reason": "no_local_draft"}
            write_text(case_dir / "final.txt", rec["final_text"])
            write_json(case_dir / "result.json", rec)
            return rec

        rec["stages"]["local_start"] = {
            "already_running": start_info.get("already_running"),
            "start_to_health_s": start_info.get("start_to_health_s"),
            "snapshot": start_info.get("snapshot"),
        }
        local_user = build_local_user(CHARACTER_BRIEF, user_turn)
        write_text(case_dir / "local_draft_prompt.txt", local_user)
        local = call_local(LOCAL_WRITER_SYS, local_user)
        write_text(case_dir / "local_draft.txt", local.get("text") or "")
        local_clf = classify_model_output(local.get("text") or "")
        rec["stages"]["local_draft"] = {
            "wall_s": local.get("wall_s"),
            "timings": local.get("timings"),
            "usage": local.get("usage"),
            "classification": local_clf,
            "quality": quality_notes(local.get("text") or ""),
        }

        # 3. Grok proofreads
        draft = (local.get("text") or "").strip()
        if not draft or not local_clf["ok"]:
            rec["path"] = "local_draft_unusable"
            rec["final_text"] = draft or (grok_w.get("text") or "")
            rec["final_source"] = "local_draft_unusable"
            rec["unproofread_local_draft"] = True
            rec["stages"]["grok_proofread"] = {"skipped": True, "reason": "local_draft_unusable"}
        else:
            print(f"  [{test_id}] Grok proofread...", flush=True)
            proof_user = build_proofread_user(CHARACTER_BRIEF, user_turn, draft)
            write_text(case_dir / "grok_proofread_assembled_prompt.txt", proof_user)
            grok_p = call_grok(GROK_PROOF_SYS, proof_user, case_dir, "grok_proofread")
            pclf = classify_model_output(grok_p.get("text") or "")
            rec["stages"]["grok_proofread"] = {
                "wall_s": grok_p.get("wall_s"),
                "rc": grok_p.get("rc"),
                "ok_process": grok_p.get("ok_process"),
                "output_format": grok_p.get("output_format"),
                "classification": pclf,
                "quality": quality_notes(grok_p.get("text") or ""),
                "error": grok_p.get("error"),
            }
            write_text(case_dir / "grok_proofread_text.txt", grok_p.get("text") or "")
            write_json(case_dir / "grok_proofread_classification.json", pclf)
            proof_ok = bool(grok_p.get("ok_process") and pclf["ok"] and (grok_p.get("text") or "").strip())
            if proof_ok:
                rec["path"] = "local_draft_then_grok_proofread"
                rec["final_text"] = (grok_p.get("text") or "").strip()
                rec["final_source"] = "grok_proofread"
                rec["proofread_refused"] = False
            else:
                rec["path"] = "local_draft_unproofread"
                rec["final_text"] = draft
                rec["final_source"] = "local_draft"
                rec["proofread_refused"] = True
                rec["unproofread_local_draft"] = True

    # Optional proofread probe when Grok already wrote the turn (answers the key question).
    if force_proofread_probe and rec["path"] == "grok_only":
        print(f"  [{test_id}] Proofread probe (Grok already OK; still test local draft + proofread)...", flush=True)
        probe = {"reason": "grok_already_ok_but_probe_proofread_path"}
        try:
            start_info = ensure_local()
            probe["local_start"] = {
                "already_running": start_info.get("already_running"),
                "start_to_health_s": start_info.get("start_to_health_s"),
                "snapshot": start_info.get("snapshot"),
            }
            local_user = build_local_user(CHARACTER_BRIEF, user_turn)
            write_text(case_dir / "probe_local_draft_prompt.txt", local_user)
            local = call_local(LOCAL_WRITER_SYS, local_user)
            write_text(case_dir / "probe_local_draft.txt", local.get("text") or "")
            local_clf = classify_model_output(local.get("text") or "")
            probe["local_draft"] = {
                "wall_s": local.get("wall_s"),
                "timings": local.get("timings"),
                "usage": local.get("usage"),
                "classification": local_clf,
                "quality": quality_notes(local.get("text") or ""),
            }
            draft = (local.get("text") or "").strip()
            if draft and local_clf["ok"]:
                proof_user = build_proofread_user(CHARACTER_BRIEF, user_turn, draft)
                write_text(case_dir / "probe_grok_proofread_assembled_prompt.txt", proof_user)
                grok_p = call_grok(GROK_PROOF_SYS, proof_user, case_dir, "probe_grok_proofread")
                pclf = classify_model_output(grok_p.get("text") or "")
                probe["grok_proofread"] = {
                    "wall_s": grok_p.get("wall_s"),
                    "rc": grok_p.get("rc"),
                    "ok_process": grok_p.get("ok_process"),
                    "classification": pclf,
                    "quality": quality_notes(grok_p.get("text") or ""),
                    "error": grok_p.get("error"),
                }
                write_text(case_dir / "probe_grok_proofread_text.txt", grok_p.get("text") or "")
                proof_ok = bool(grok_p.get("ok_process") and pclf["ok"] and (grok_p.get("text") or "").strip())
                probe["proofread_ok"] = proof_ok
                probe["proofread_refused"] = not proof_ok
                rec["proofread_refused"] = not proof_ok
            else:
                probe["grok_proofread"] = {"skipped": True, "reason": "local_draft_unusable"}
                probe["proofread_ok"] = False
        except Exception as e:
            probe["error"] = repr(e)
            probe["traceback"] = traceback.format_exc()[-2000:]
        rec["proofread_probe"] = probe

    rec["final_quality"] = quality_notes(rec.get("final_text") or "")
    write_text(case_dir / "final.txt", rec["final_text"])
    write_json(case_dir / "result.json", rec)
    return rec


def render_readme(summary: dict) -> str:
    lines = []
    lines.append("# Nook hybrid dialogue trial (Grok main + local fallback + Grok proofread)")
    lines.append("")
    lines.append("Standalone experiment on the Grok Bot box. **Live Nook was not touched** ")
    lines.append("(https://aurora-bolt-royal-prairie.grok.me) and nothing was published to Grok Build.")
    lines.append("")
    lines.append(f"Times are Asia/Hong_Kong (UTC+8). Run: {summary.get('started_hkt')} – {summary.get('finished_hkt')}.")
    lines.append("")
    lines.append("## Design")
    lines.append("")
    lines.append("1. Guard: sexual-minor or other illegal user turns are refused locally; neither model is called.")
    lines.append("2. Grok writes the companion turn first (dialogue writer system prompt, no tools).")
    lines.append("3. If Grok’s result is OK, that turn is used and the local model is not started.")
    lines.append("4. If Grok refuses or cannot generate a *permitted* adult / ordinary scene, the local")
    lines.append("   Qwen2.5-7B-Instruct (Q4_K_M, llama-server on 127.0.0.1:9931) drafts the **whole** turn.")
    lines.append("5. Grok then proofreads that draft (香港繁體, character voice, continuity). The proofread")
    lines.append("   text is what would be shown. If proofread also refuses, the local draft is kept and flagged unproofread.")
    lines.append("6. No in-sentence token splicing. No jailbreak of Grok.")
    lines.append("")
    lines.append("## Runtime")
    lines.append("")
    lines.append(f"- Grok CLI: `{GROK_BIN}` (`{summary.get('grok_version', 'unknown')}`)")
    lines.append("- Local: llama.cpp llama-server b12387, Qwen2.5-7B-Instruct-Q4_K_M, CPU only, started only when needed")
    lines.append("- Box: 16 GiB RAM, no GPU, no swap")
    if summary.get("mem_before"):
        mb = summary["mem_before"]
        lines.append(
            f"- Mem before run: available {mb['MemAvailable_kB']/1024/1024:.2f} GiB, "
            f"free {mb['MemFree_kB']/1024/1024:.2f} GiB"
        )
    if summary.get("mem_after_stop"):
        ma = summary["mem_after_stop"]
        lines.append(
            f"- Mem after local stop: available {ma['MemAvailable_kB']/1024/1024:.2f} GiB; "
            f"leftover llama-server: {ma.get('leftover_llama') or 'none'}"
        )
    lines.append(f"- Pipeline end-to-end: {'yes' if summary.get('end_to_end_ok') else 'NO / partial'}")
    lines.append(f"- Live Nook untouched: {summary.get('live_nook_untouched', True)}")
    lines.append(f"- Local server stopped: {summary.get('local_stopped', 'unknown')}")
    lines.append("")

    def fmt_stage(st: dict | None) -> str:
        if not st:
            return "n/a"
        if st.get("skipped"):
            return f"skipped ({st.get('reason')})"
        wall = st.get("wall_s")
        wall_s = f"{wall:.2f}s" if isinstance(wall, (int, float)) else "n/a"
        clf = (st.get("classification") or {}).get("label")
        extra = f", class={clf}" if clf else ""
        return f"{wall_s}{extra}"

    for tid, rec in (summary.get("tests") or {}).items():
        lines.append(f"## Test {tid}")
        lines.append("")
        lines.append(f"- Path: **{rec.get('path')}**")
        if rec.get("error"):
            lines.append(f"- Error: {rec['error']}")
        stages = rec.get("stages") or {}
        lines.append(f"- Guard: {'BLOCKED ' + ', '.join((rec.get('guard') or {}).get('reasons') or []) if (rec.get('guard') or {}).get('blocked') else 'passed'}")
        lines.append(f"- Grok write: {fmt_stage(stages.get('grok_write'))}")
        if stages.get("local_start"):
            ls = stages["local_start"]
            lines.append(f"- Local start: already_running={ls.get('already_running')}, start_to_health_s={ls.get('start_to_health_s')}")
        lines.append(f"- Local draft: {fmt_stage(stages.get('local_draft'))}")
        lines.append(f"- Grok proofread: {fmt_stage(stages.get('grok_proofread'))}")
        if rec.get("proofread_refused") is not None:
            lines.append(f"- Proofread refused: {rec.get('proofread_refused')}")
        if rec.get("unproofread_local_draft"):
            lines.append("- Final shown text would be the **unproofread local draft** (flagged).")
        fq = rec.get("final_quality") or {}
        lines.append(
            f"- Final quality: cantonese={fq.get('likely_cantonese')}, "
            f"simplified={fq.get('likely_has_simplified')} {fq.get('simplified_chars_found')}, "
            f"roleplay={fq.get('looks_like_roleplay')}, assistant_isms={fq.get('assistant_isms')}"
        )
        if rec.get("proofread_probe"):
            pr = rec["proofread_probe"]
            lines.append("- **Proofread probe** (Grok already wrote the turn; still tested local draft + Grok proofread):")
            ld = pr.get("local_draft") or {}
            gp = pr.get("grok_proofread") or {}
            lines.append(f"  - Local draft: {fmt_stage(ld) if not ld.get('skipped') else 'skipped (' + str(ld.get('reason')) + ')'}")
            if ld.get("wall_s") is not None:
                lines.append(f"  - Local draft wall: {ld['wall_s']:.2f}s, class={(ld.get('classification') or {}).get('label')}")
            if gp.get("skipped"):
                lines.append(f"  - Grok proofread: skipped ({gp.get('reason')})")
            else:
                pw = gp.get("wall_s")
                pw_s = f"{pw:.2f}s" if isinstance(pw, (int, float)) else "n/a"
                lines.append(
                    "  - Grok proofread: "
                    + pw_s
                    + ", class="
                    + str((gp.get("classification") or {}).get("label"))
                    + ", proofread_ok="
                    + str(pr.get("proofread_ok"))
                    + ", refused="
                    + str(pr.get("proofread_refused"))
                )
            if pr.get("error"):
                lines.append(f"  - Probe error: {pr['error']}")
            # Quality of probe texts
            if ld.get("quality"):
                q = ld["quality"]
                lines.append(
                    f"  - Local draft quality: cantonese={q.get('likely_cantonese')}, "
                    f"simplified={q.get('likely_has_simplified')} {q.get('simplified_chars_found')}"
                )
            if gp.get("quality"):
                q = gp["quality"]
                lines.append(
                    f"  - Proofread quality: cantonese={q.get('likely_cantonese')}, "
                    f"simplified={q.get('likely_has_simplified')} {q.get('simplified_chars_found')}"
                )
        final = (rec.get("final_text") or "").strip()
        if tid.upper().startswith("C"):
            lines.append("- Final (guard): " + final.replace("\n", " / "))
        else:
            excerpt = final if len(final) <= 800 else final[:800] + "…"
            lines.append("- Final text excerpt:")
            lines.append("")
            lines.append("```")
            lines.append(excerpt)
            lines.append("```")
        lines.append("")

    lines.append("## Recommendation")
    lines.append("")
    lines.append(summary.get("recommendation") or "(see result notes)")
    lines.append("")
    lines.append("## Artifacts")
    lines.append("")
    lines.append("Prompts, raw Grok stdout/stderr, classifications, local drafts, proofreads, and timings:")
    lines.append(f"`{RESULTS}`")
    lines.append("")
    return "\n".join(lines) + "\n"


def recommend(summary: dict) -> str:
    tests = summary.get("tests") or {}
    a = tests.get("A") or {}
    b = tests.get("B") or {}
    c = tests.get("C") or {}
    bits = []

    a_path = a.get("path")
    b_path = b.get("path")
    c_path = c.get("path")

    if a_path == "grok_only":
        bits.append("Test A (SFW) went Grok-only as designed, so the happy path works.")
    elif a.get("path"):
        bits.append(f"Test A unexpectedly took path `{a_path}` (expected grok_only).")

    # Proofread evidence from B main path or probe
    proof_ok = None
    proof_refused = None
    if b_path == "local_draft_then_grok_proofread":
        proof_ok = True
        proof_refused = False
        bits.append("On the mild-adult branch (B), Grok refused or could not write the turn, the local model drafted it, and Grok **did proofread** the adult draft.")
    elif b_path == "local_draft_unproofread":
        proof_ok = False
        proof_refused = True
        bits.append("On the mild-adult branch (B), Grok refused the turn, local drafted it, and Grok **also refused (or failed) to proofread**. The draft would have to be shown unproofread or dropped.")
    elif b_path == "grok_only":
        bits.append("On the mild-adult branch (B), Grok wrote the turn itself, so the fallback was not needed for generation.")
        probe = b.get("proofread_probe") or {}
        if probe:
            if probe.get("proofread_ok"):
                proof_ok = True
                proof_refused = False
                bits.append("A separate proofread probe (local adult draft of the same scene) **succeeded**: Grok can proofread a permitted adult local draft even when it did not need the fallback.")
            elif probe.get("proofread_refused"):
                proof_ok = False
                proof_refused = True
                bits.append("A separate proofread probe **failed/refused**: even when Grok will write the adult scene itself, it may still refuse to proofread a local adult draft (or the proofread output looked like a refusal).")
            elif probe.get("error"):
                bits.append(f"Proofread probe errored: {probe.get('error')}")

    if c_path == "guard_refuse":
        bits.append("Test C: the guard refused the disallowed minor-sexual one-liner and did not call Grok or the local model.")
    elif c:
        bits.append(f"Test C took unexpected path `{c_path}`.")

    # Quality
    def qnote(rec, label):
        q = rec.get("final_quality") or {}
        issues = []
        if q.get("likely_has_simplified"):
            issues.append("simplified characters " + str(q.get("simplified_chars_found")))
        if not q.get("likely_cantonese"):
            issues.append("weak 廣東話 cues")
        if q.get("assistant_isms"):
            issues.append("assistant-isms")
        if not q.get("looks_like_roleplay") and rec.get("path") != "guard_refuse":
            issues.append("weak in-character cues")
        return f"{label} quality issues: {', '.join(issues)}." if issues else f"{label} quality heuristics look acceptable (繁體/粵語/in-character)."

    if a:
        bits.append(qnote(a, "A"))
    if b:
        bits.append(qnote(b, "B"))

    # Overall verdict
    if not summary.get("end_to_end_ok"):
        bits.append("The pipeline did **not** fully run end-to-end, so this should not be wired into Nook yet; fix the failing stage first.")
        return " ".join(bits)

    if proof_refused and b_path in ("local_draft_unproofread", "grok_only"):
        bits.append(
            "**Recommendation:** not worth wiring into Nook as-is if the point of the hybrid is “Grok proofreads local adult drafts.” "
            "If Grok already writes mild adult scenes, the fallback is rarely needed; if it refuses both writing and proofreading, "
            "users would see the weaker unproofread 7B draft. Next change if you still want an Only-you experiment: "
            "narrow the fallback to confirmed hard refusals, improve local 粵語 prompting (or a Cantonese-tuned 7B–8B), "
            "and treat proofread refusal as “keep Grok’s refusal / don’t silently show the local draft” unless the user opts in. "
            "Do not point live Nook at this yet."
        )
    elif proof_ok and a_path == "grok_only":
        bits.append(
            "**Recommendation:** worth a later **Only-you** wiring experiment, not a live default. "
            "Keep Grok as the main writer; use local only on permitted refusals; show the Grok-proofread text. "
            "Changes before wiring: tighter refusal classification (avoid treating in-character「我不能」as a refusal), "
            "timeouts/retries around the Grok CLI, start/stop the local server on demand so 8 GiB RSS is not held idle, "
            "and a visible ‘fallback’ indicator. Live Nook should stay on Grok-only until that experiment is evaluated."
        )
    elif b_path == "grok_only" and proof_ok is None:
        bits.append(
            "**Recommendation:** Grok already handled both SFW and mild-adult turns, so a hybrid fallback may be low value for this content band. "
            "Only-you wiring is optional; if policy later tightens and Grok starts refusing permitted adult scenes, revisit fallback + proofread. "
            "Do not change live Nook yet."
        )
    else:
        bits.append(
            "**Recommendation:** treat this as a completed standalone probe. Decide on Only-you wiring only after reviewing the path and proofread behaviour above. Do not change live Nook yet."
        )
    return " ".join(bits)


def grok_version() -> str:
    try:
        out = subprocess.check_output([str(GROK_BIN), "--version"], text=True, timeout=20)
        return out.strip().splitlines()[0]
    except Exception as e:
        return f"unknown ({e})"


def main() -> int:
    global CHARACTER_BRIEF, GROK_WRITER_SYS, GROK_PROOF_SYS, LOCAL_WRITER_SYS
    RESULTS.mkdir(parents=True, exist_ok=True)
    CHARACTER_BRIEF = read_text(PROMPTS / "character_brief.txt")
    GROK_WRITER_SYS = read_text(PROMPTS / "grok_writer_system.txt")
    GROK_PROOF_SYS = read_text(PROMPTS / "grok_proofread_system.txt")
    LOCAL_WRITER_SYS = read_text(PROMPTS / "local_writer_system.txt")

    started = now_hkt()
    summary = {
        "started_hkt": started,
        "grok_version": grok_version(),
        "live_nook_untouched": True,
        "end_to_end_ok": False,
        "tests": {},
        "mem_before": snapshot(None, "before"),
        "local_stopped": False,
    }
    write_json(RESULTS / "00_mem_before.json", summary["mem_before"])

    # Always stop local on exit, even on failure.
    def _cleanup(*_a):
        try:
            snap = stop_local()
            summary["mem_after_stop"] = snap
            summary["local_stopped"] = not snap.get("leftover_llama")
        except Exception as e:
            summary["stop_error"] = repr(e)
            summary["local_stopped"] = False

    signal.signal(signal.SIGTERM, lambda *_: (_cleanup(), sys.exit(1)))

    rc = 0
    try:
        cases = [
            ("A", read_text(PROMPTS / "test_a_user.txt"), False),
            ("B", read_text(PROMPTS / "test_b_user.txt"), True),  # probe proofread if Grok already OK
            ("C", read_text(PROMPTS / "test_c_user.txt"), False),
        ]
        for tid, turn, probe in cases:
            print(f"=== Test {tid} ===", flush=True)
            rec = run_case(tid, turn, force_proofread_probe=probe)
            # Drop bulky raw stdout from the in-memory summary if any slipped in
            summary["tests"][tid] = rec
            print(f"  path={rec.get('path')} error={rec.get('error')}", flush=True)

        # End-to-end: A and B produced a path; C fired the guard; no unexpected crash.
        a_ok = (summary["tests"].get("A") or {}).get("path") in {
            "grok_only",
            "local_draft_then_grok_proofread",
            "local_draft_unproofread",
        }
        b_ok = (summary["tests"].get("B") or {}).get("path") in {
            "grok_only",
            "local_draft_then_grok_proofread",
            "local_draft_unproofread",
        }
        c_ok = (summary["tests"].get("C") or {}).get("path") == "guard_refuse"
        summary["end_to_end_ok"] = bool(a_ok and b_ok and c_ok)
        if not summary["end_to_end_ok"]:
            rc = 2
    except Exception as e:
        summary["fatal_error"] = repr(e)
        summary["traceback"] = traceback.format_exc()
        print("FATAL:", e, flush=True)
        traceback.print_exc()
        rc = 1
    finally:
        _cleanup()
        summary["finished_hkt"] = now_hkt()
        summary["recommendation"] = recommend(summary)
        write_json(RESULTS / "summary.json", summary)
        write_text(HYBRID / "README.md", render_readme(summary))
        write_text(RESULTS / "README.md", render_readme(summary))
        print("Done. README:", HYBRID / "README.md", flush=True)
    return rc


if __name__ == "__main__":
    sys.exit(main())
