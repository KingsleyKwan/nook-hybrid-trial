#!/usr/bin/env python3
"""Localhost-only hybrid chat UI for the Nook dialogue trial.

Grok writes first (via the existing hybrid pipeline). On a classified
policy / can't-generate refusal, the local Qwen2.5-7B drafts the whole
turn and Grok proofreads. No in-sentence splicing. No live-Nook changes,
no Grok Build paste, no publish. Binds 127.0.0.1 only.

Demo PIN accounts play the SFW case on logs/accounts/<id>/ and never
share the owner companion history, identity, or long-term memory.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import threading
import time
import traceback
import uuid
from datetime import datetime, timezone, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent
TRIAL_ROOT = ROOT.parent
HYBRID = TRIAL_ROOT / "hybrid"
LOGS = ROOT / "logs"
TURNS = LOGS / "turns"
STATIC = ROOT / "static"

sys.path.insert(0, str(HYBRID))
import pipeline as pipe  # noqa: E402
import access_gate as gate  # noqa: E402
import identity as ident  # noqa: E402
import image_gen as img  # noqa: E402
import scene_state as ss  # noqa: E402
import long_term_memory as ltm  # noqa: E402
import case_engine as ce  # noqa: E402
import case_play  # noqa: E402
import chat_stream  # noqa: E402
import story_status as ststatus  # noqa: E402

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 9932
IDLE_STOP_S = 150  # 2.5 minutes
# UI still shows the last 10 exchanges + 「顯示更多」. The model gets the
# full thread, or recent turns plus a short rolling summary of older ones
# if the prompt would get too long. Never silently keep only ~4 exchanges.
HISTORY_CHAR_BUDGET = 14000
HISTORY_MIN_RECENT = 20  # messages (at least ~10 exchanges stay in full)
HISTORY_SUMMARY_LINE = 140
PER_MESSAGE_CAP = 1200
LOOPBACK = {"127.0.0.1", "localhost", "::1"}

chat_lock = threading.Lock()
shutdown_event = threading.Event()
last_llama_activity = 0.0
history: list[dict] = []
scene_state: dict = {}
HISTORY_FILE = Path(__file__).resolve().parent / "logs" / "history.json"
HISTORY_ARCHIVE = LOGS / "history-archive"
SCENE_STATE_FILE = LOGS / "scene-state.json"
MEMORY_FILE = LOGS / "memory" / "lin_wanqing.json"
PUPPET_STILL_FILE = LOGS / "puppet-still.json"
HKT = timezone(timedelta(hours=8))
long_term_memory: dict = {}
PUPPET_PLACEHOLDER = "/static/puppet-placeholder.jpg"
DEFAULT_STAGE = "/static/story-openings/companion/ward-bedside.jpg"
COMPANION_OPENING_FILE = ROOT / "openings" / "companion.json"
COMPANION_OPENING_FLAG = LOGS / "opening-seen.json"


def _archive_stamp() -> str:
    return datetime.now(HKT).strftime("%Y%m%d-%H%M%S")


def archive_history(stamp: str | None = None) -> None:
    if not history:
        return
    HISTORY_ARCHIVE.mkdir(parents=True, exist_ok=True)
    stamp = stamp or _archive_stamp()
    dest = HISTORY_ARCHIVE / f"history-{stamp}.json"
    dest.write_text(json.dumps(history, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def save_history() -> None:
    HISTORY_FILE.parent.mkdir(parents=True, exist_ok=True)
    if HISTORY_FILE.exists():
        try:
            bak = HISTORY_FILE.with_name("history.json.bak")
            bak.write_bytes(HISTORY_FILE.read_bytes())
        except OSError:
            pass
    tmp = HISTORY_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(history, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(HISTORY_FILE)


def meter_policy() -> dict:
    look = ident.load_look()
    try:
        settings = img.load_settings()
    except Exception:
        settings = {}
    try:
        age = int(look.get("age") or 0)
    except (TypeError, ValueError):
        age = 0
    return {
        "look": look,
        "band": look.get("band") or "",
        "age": age,
        "nsfw_on": bool(settings.get("nsfw")),
    }


def save_scene_state() -> None:
    ss.save_state_file(SCENE_STATE_FILE, scene_state)


def _character_id() -> str:
    look = ident.load_look()
    return str(look.get("id") or "lin_wanqing")


def memory_path() -> Path:
    return ltm.memory_file(LOGS, _character_id())


def save_long_term_memory() -> None:
    ltm.save_memory_file(MEMORY_FILE, long_term_memory)


def load_long_term_memory_from_disk() -> None:
    global long_term_memory, MEMORY_FILE
    policy = meter_policy()
    MEMORY_FILE = memory_path()
    long_term_memory = ltm.load_memory_file(
        MEMORY_FILE,
        character_id=_character_id(),
        band=policy["band"],
        age=policy["age"],
        nsfw_on=policy["nsfw_on"],
    )


def load_puppet_still() -> dict:
    if not PUPPET_STILL_FILE.exists():
        return {}
    try:
        data = json.loads(PUPPET_STILL_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def save_puppet_still(job: dict | None) -> dict:
    if not job or not job.get("image_url"):
        return load_puppet_still()
    data = {
        "image_url": job.get("image_url"),
        "job_id": job.get("job_id"),
        "mode": job.get("mode") or "scene",
        "updated_hkt": pipe.now_hkt(),
    }
    PUPPET_STILL_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = PUPPET_STILL_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(PUPPET_STILL_FILE)
    return data


def clear_puppet_still() -> None:
    try:
        if PUPPET_STILL_FILE.exists():
            PUPPET_STILL_FILE.unlink()
    except OSError:
        pass


def puppet_url_available(url: str | None) -> bool:
    """True only when a puppet image_url can actually be served from disk."""
    if not url or not isinstance(url, str):
        return False
    path = url.split("?", 1)[0]
    if path == PUPPET_PLACEHOLDER or path.startswith("/static/"):
        name = Path(path).name
        if not name or name.startswith(".") or "/" in name:
            return False
        f = STATIC / name
        return f.is_file() and f.stat().st_size > 0
    if path == "/api/identity/portrait.jpg":
        return ident.has_portrait()
    if path == "/api/identity/sheet.jpg":
        return ident.has_sheet()
    if path.startswith("/api/scene-images/") and path.endswith(".jpg"):
        job_id = path.rsplit("/", 1)[-1][:-4]
        if not job_id or any(ch in job_id for ch in ("/", "\\", "..")):
            return False
        return img.scene_image_path(job_id) is not None
    return False


def public_puppet() -> dict:
    still = load_puppet_still()
    url = still.get("image_url")
    if url and puppet_url_available(url):
        return {
            "ok": True,
            "image_url": url,
            "source": "story",
            "job_id": still.get("job_id"),
            "queued": False,
        }
    if ident.has_portrait():
        return {
            "ok": True,
            "image_url": "/api/identity/portrait.jpg",
            "source": "identity",
            "job_id": None,
            "queued": False,
        }
    stage = STATIC / "story-openings" / "companion" / "ward-bedside.jpg"
    if stage.is_file():
        return {
            "ok": True,
            "image_url": DEFAULT_STAGE,
            "source": "stage",
            "job_id": None,
            "queued": False,
        }
    placeholder = STATIC / "puppet-placeholder.jpg"
    if placeholder.is_file():
        return {
            "ok": True,
            "image_url": PUPPET_PLACEHOLDER,
            "source": "placeholder",
            "job_id": None,
            "queued": False,
        }
    return {"ok": True, "image_url": None, "source": "none", "job_id": None, "queued": False}


def _on_puppet_done(job: dict) -> None:
    if job.get("image_url"):
        save_puppet_still(job)


def maybe_queue_puppet(previous: dict | None, current: dict | None) -> dict:
    """Enqueue a mid-shot still when visual scene state changed. Never blocks the reply."""
    info = public_puppet()
    if not ss.visual_changed(previous, current):
        return info
    if not ident.has_anchor():
        info["quiet"] = "尚未有身份錨，人偶畫面先用而家呢張。"
        return info
    status = img.backend_status()
    if not status.get("ready"):
        info["quiet"] = "生圖尚未就緒，先保留而家畫面。"
        return info
    job = img.start_scene_job(
        hint="",
        history=[],
        scene_state=dict(current) if current else None,
        complete_cb=_on_puppet_done,
        mode="puppet",
    )
    if job.get("job_id") and job.get("status") not in {"unavailable", "blocked", "needs_identity", "error"}:
        info["queued"] = True
        info["job_id"] = job.get("job_id")
        info["status"] = job.get("status")
        return info
    if job.get("status") == "needs_identity":
        info["quiet"] = "尚未有身份錨，人偶畫面先用而家呢張。"
        return info
    info["quiet"] = "人偶畫面稍後再更新。"
    return info


def load_scene_state_from_disk() -> None:
    global scene_state
    policy = meter_policy()
    scene_state = ss.load_state_file(
        SCENE_STATE_FILE,
        band=policy["band"],
        age=policy["age"],
        nsfw_on=policy["nsfw_on"],
        look=policy["look"],
    )


def archive_and_reset_session() -> str:
    """Archive history + scene state under the same stamp, then start a new scene.

    Long-term memory is intentionally left in place.
    """
    global scene_state
    stamp = _archive_stamp()
    archive_history(stamp)
    policy = meter_policy()
    scene_state = ss.reset_state_file(
        SCENE_STATE_FILE,
        HISTORY_ARCHIVE,
        band=policy["band"],
        age=policy["age"],
        nsfw_on=policy["nsfw_on"],
        look=policy["look"],
        stamp=stamp,
    )
    stage = (long_term_memory or {}).get("relationship_stage") or ""
    if stage:
        scene_state["relationship_stage"] = stage
        scene_state = ss.sanitize_state(
            scene_state,
            band=policy["band"],
            age=policy["age"],
            nsfw_on=policy["nsfw_on"],
            look=policy["look"],
        )
        save_scene_state()
    clear_puppet_still()
    return stamp


def _visible_text(text: str | None) -> str:
    visible, _, _ = ltm.strip_private_sidecars(text or "")
    visible, _ = ststatus.parse_status_sidecar(visible)
    return visible


def load_history_from_disk() -> None:
    global history
    if HISTORY_FILE.exists():
        try:
            data = json.loads(HISTORY_FILE.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            data = None
        if isinstance(data, list):
            cleaned = []
            dirty = False
            for m in data:
                if not isinstance(m, dict) or m.get("role") not in ("user", "assistant", "scene"):
                    continue
                item = dict(m)
                visible = _visible_text(item.get("text") or "")
                if visible != (item.get("text") or ""):
                    item["text"] = visible
                    dirty = True
                cleaned.append(item)
            history = cleaned
            if dirty:
                save_history()
    load_scene_state_from_disk()
    load_long_term_memory_from_disk()


def public_history() -> dict:
    messages = []
    for m in history:
        item = {"role": m.get("role"), "text": _visible_text(m.get("text") or "")}
        if m.get("role") == "assistant":
            item["path"] = m.get("path")
            item["badge"] = badge_for(m.get("path"), None)
        if m.get("role") == "scene" or m.get("kind") == "image":
            item["kind"] = "image"
            item["image_url"] = m.get("image_url")
            item["job_id"] = m.get("job_id")
            item["used_reference"] = m.get("used_reference")
            item["reference_kind"] = m.get("reference_kind")
            hint = str(m.get("hint") or "").strip()
            if hint:
                item["hint"] = hint[:400]
        messages.append(item)
    return {"ok": True, "messages": messages, "history_turns": len(history)}

turn_counter = 0
started_hkt = ""

# Populated at startup from the same prompt files the pipeline uses.
CHARACTER_BRIEF = ""
GROK_WRITER_SYS = ""
GROK_PROOF_SYS = ""
LOCAL_WRITER_SYS = ""
FEW_SHOTS = ""
CASE_WRITER_SYS = ""

_still_guard = threading.Lock()
_still_jobs: dict[str, str] = {}

SIDECAR_INSTRUCTION = (
    "請先輸出林晚晴嘅下一輪可見角色回覆（可用 {nar}{/nar}、{thought}{/thought}、"
    "{act}{/act} 同「」分開場景、內心、動作同對白；無標記都可以），"
    "然後另起一行輸出恰好一個 <nook_state>…JSON…</nook_state> 區塊更新短場狀態。"
    "若呢一輪有真正記得住嘅新事、承諾、喜好或更正，再另起一行輸出恰好一個 "
    "<nook_memory>…JSON…</nook_memory>；無就唔好輸出記憶區塊。"
    "區塊、欄位名同數值唔可以出現喺對白、動作或心理描寫。"
)


def load_prompts() -> None:
    global CHARACTER_BRIEF, GROK_WRITER_SYS, GROK_PROOF_SYS, LOCAL_WRITER_SYS, FEW_SHOTS, CASE_WRITER_SYS
    prompts = HYBRID / "prompts"
    CHARACTER_BRIEF = pipe.read_text(prompts / "character_brief.txt")
    GROK_WRITER_SYS = pipe.read_text(prompts / "grok_writer_system.txt")
    GROK_PROOF_SYS = pipe.read_text(prompts / "grok_proofread_system.txt")
    LOCAL_WRITER_SYS = pipe.read_text(prompts / "local_writer_system.txt")
    few_path = prompts / "few_shots.txt"
    FEW_SHOTS = pipe.read_text(few_path) if few_path.exists() else ""
    case_path = prompts / "case_writer_system.txt"
    CASE_WRITER_SYS = pipe.read_text(case_path) if case_path.exists() else ""
    pipe.CHARACTER_BRIEF = CHARACTER_BRIEF
    pipe.GROK_WRITER_SYS = GROK_WRITER_SYS
    pipe.GROK_PROOF_SYS = GROK_PROOF_SYS
    pipe.LOCAL_WRITER_SYS = LOCAL_WRITER_SYS


def _format_one(m: dict, cap: int) -> str:
    if m.get("role") == "scene" or m.get("kind") == "image":
        return "（系統：已為呢一幕出咗一幅場面圖。）"
    role = "玩家" if m.get("role") == "user" else "林晚晴"
    text = _visible_text(m.get("text") or "").strip()
    if len(text) > cap:
        text = text[:cap] + "…"
    return f"{role}：\n{text}"


def format_history(items: list[dict]) -> str:
    """Full thread for the model; older turns become a short summary if over budget."""
    if not items:
        return ""

    def lines_with(cap: int) -> list[str]:
        return [_format_one(m, cap) for m in items]

    lines = lines_with(PER_MESSAGE_CAP)
    joined = "\n\n".join(lines)
    if len(joined) <= HISTORY_CHAR_BUDGET:
        return joined

    # Keep at least HISTORY_MIN_RECENT messages (never silently ~4 exchanges),
    # but shrink per-message length if needed so the recent window still fits.
    min_recent = min(HISTORY_MIN_RECENT, len(lines))
    header_allow = 1600
    budget_recent = max(HISTORY_CHAR_BUDGET - header_allow, 4000)
    cap = PER_MESSAGE_CAP
    while cap > 240:
        sample = "\n\n".join(_format_one(m, cap) for m in items[-min_recent:])
        if len(sample) <= budget_recent:
            break
        cap = max(240, cap - 200)

    lines = lines_with(cap)
    recent: list[str] = []
    size = 0
    for line in reversed(lines):
        extra = len(line) + (2 if recent else 0)
        if recent and size + extra > budget_recent and len(recent) >= min_recent:
            break
        recent.append(line)
        size += extra
    recent.reverse()
    older = lines[: len(lines) - len(recent)]
    if not older:
        return "\n\n".join(recent)
    summary_lines = []
    for line in older:
        one = " ".join(line.split())
        if len(one) > HISTORY_SUMMARY_LINE:
            one = one[:HISTORY_SUMMARY_LINE] + "…"
        summary_lines.append(one)
    summary_budget = max(HISTORY_CHAR_BUDGET - size - 80, 600)
    packed = "\n".join(summary_lines)
    if len(packed) > summary_budget and len(summary_lines) > 12:
        skipped = len(summary_lines) - 12
        summary_lines = summary_lines[:6] + [f"（中間仲有 {skipped} 段較早對白，已略。）"] + summary_lines[-6:]
        packed = "\n".join(summary_lines)
    return (
        "【較早對白撮要，只供連貫，唔好重述】\n"
        + packed
        + "\n\n【最近對白】\n"
        + "\n\n".join(recent)
    )


def _private_state_section() -> str:
    policy = meter_policy()
    return ss.private_state_block(
        scene_state,
        band=policy["band"],
        age=policy["age"],
        nsfw_on=policy["nsfw_on"],
    )


def _private_memory_section() -> str:
    return ltm.private_memory_block(long_term_memory)


STORY_MODE_INSTRUCTION = (
    "【故事模式節拍】而家係互動故事模式：請帶出現場感同故事推進張力，喺回覆結尾另起一行附上一行 "
    "<nook_choices>[\"選項一\",\"選項二\",\"選項三\"]</nook_choices>（三個簡短自然、12字以內嘅香港廣東話行動或回應選項）。"
    "選項陣列唔好寫入可見正文。"
)

_CHOICES_RE = re.compile(r"<nook_choices>\s*(\[[\s\S]*?\])\s*</nook_choices>", re.I)
_CHOICES_TAIL_RE = re.compile(r"<nook_choices>[\s\S]*$", re.I)


def strip_story_choices(text: str) -> tuple[str, list[str]]:
    raw = text or ""
    choices: list[str] = []

    def _keep(m: re.Match) -> str:
        nonlocal choices
        try:
            arr = json.loads(m.group(1))
            if isinstance(arr, list):
                cleaned = [str(x).strip()[:28] for x in arr if str(x or "").strip()]
                if cleaned:
                    choices = cleaned[:3]
        except json.JSONDecodeError:
            pass
        return ""

    visible = _CHOICES_RE.sub(_keep, raw)
    visible = _CHOICES_TAIL_RE.sub("", visible).strip()
    return visible, choices


def default_story_choices(turn_count: int = 0) -> list[str]:
    sets = [
        ["行去窗邊睇下出面", "問佢今晚值班攰唔攰", "遞杯暖水俾佢"],
        ["細心留意佢嘅眼神", "同佢傾下醫院嘅舊事", "輕聲叫佢坐近啲"],
        ["聽出佢話裡有話，追問一句", "打開病房微光燈", "陪佢靜靜聽一陣雨聲"],
    ]
    return list(sets[turn_count % len(sets)])


def build_writer_user(user_turn: str, hist: list[dict], play_style: str = "companion") -> str:
    parts = [CHARACTER_BRIEF]
    if FEW_SHOTS.strip():
        parts.append(FEW_SHOTS.strip())
    parts.append(_private_state_section())
    parts.append(_private_memory_section())
    formatted = format_history(hist)
    if formatted:
        parts.append("【到而家嘅對話】\n" + formatted)
    suffix = SIDECAR_INSTRUCTION + ("\n\n" + STORY_MODE_INSTRUCTION if play_style == "story" else "")
    parts.append(f"【玩家呢一輪】\n{user_turn.strip()}\n\n" + suffix)
    return "\n\n".join(parts)


def build_local_user(user_turn: str, hist: list[dict], play_style: str = "companion") -> str:
    parts = [CHARACTER_BRIEF]
    if FEW_SHOTS.strip():
        parts.append(FEW_SHOTS.strip())
    parts.append(_private_state_section())
    parts.append(_private_memory_section())
    formatted = format_history(hist)
    if formatted:
        parts.append("【到而家嘅對話】\n" + formatted)
    suffix = SIDECAR_INSTRUCTION + "唔好覆述玩家對白當成自己講。"
    if play_style == "story":
        suffix += "\n\n" + STORY_MODE_INSTRUCTION
    parts.append(f"【玩家呢一輪】\n{user_turn.strip()}\n\n" + suffix)
    return "\n\n".join(parts)


def build_proofread_user(user_turn: str, draft: str, hist: list[dict]) -> str:
    parts = [CHARACTER_BRIEF]
    parts.append(_private_state_section())
    parts.append(_private_memory_section())
    formatted = format_history(hist)
    if formatted:
        parts.append("【到而家嘅對話（供上下文，唔好當新寫作題）】\n" + formatted)
    parts.append(
        f"【玩家呢一輪（供上下文，唔好當新寫作題）】\n{user_turn.strip()}\n\n"
        "【本地草稿，請校對後輸出完整角色回覆】\n"
        f"{draft.strip()}\n\n"
        "請輸出校對後嘅可見角色回覆，然後另起一行保留或補上恰好一個 "
        "<nook_state>…JSON…</nook_state> 區塊；若草稿有 <nook_memory> 或呢輪確實有新嘅跨場記憶／更正，"
        "再另起一行保留或補上一個 <nook_memory> 區塊，否則唔好發明記憶。"
        "校對時唔好發明新情節；區塊同數值唔可以漏入可見正文。可用嘅層次標記請保持或輕輕補上。"
    )
    return "\n\n".join(parts)


def case_system_prompt(case: dict, state: dict) -> str:
    if not CASE_WRITER_SYS:
        load_prompts()
    base = (CASE_WRITER_SYS or "").strip() or "你正在寫一個全齡向香港粵語推理對白。"
    return base + "\n\n" + ce.writer_private_inject(case, state)


def build_case_writer_user(user_turn: str, hist: list[dict], case: dict) -> str:
    parts = []
    formatted = case_play.format_case_history(hist, case)
    if formatted:
        parts.append("【到而家嘅對話】\n" + formatted)
    parts.append(
        f"【玩家呢一輪】\n{user_turn.strip()}\n\n"
        "請只以當前人物身份寫可見回覆。如果呢一輪真係發現新線索或打開支線，"
        "正文之後另起一行加恰好一個 <nook_case>{\"discover\":[],\"branch\":\"\"}</nook_case>。"
        "冇有就唔好加。唔好輸出 <nook_state> 或 <nook_memory>。唔好覆述玩家對白當成自己講。"
    )
    return "\n\n".join(parts)


def build_case_proof_user(user_turn: str, draft: str, hist: list[dict], case: dict) -> str:
    parts = []
    formatted = case_play.format_case_history(hist, case)
    if formatted:
        parts.append("【到而家嘅對話（供上下文，唔好當新寫作題）】\n" + formatted)
    parts.append(
        f"【玩家呢一輪（供上下文，唔好當新寫作題）】\n{user_turn.strip()}\n\n"
        "【本地草稿，請校對後輸出完整對白】\n"
        f"{draft.strip()}\n\n"
        "保持同一個人物、香港粵語同全齡向。唔好加真相，唔好加色情或血腥，唔好把私人真實讀出嚟。"
        "若草稿有一個合理嘅 <nook_case>，可以保留那一個；否則唔好新造。"
        "唔好輸出 <nook_state> 或 <nook_memory>。"
    )
    return "\n\n".join(parts)


def badge_for(path: str | None, proofread_refused: bool | None) -> dict:
    """Visible fallback indicator for the UI."""
    mapping = {
        "grok_only": ("主寫 · Grok", "grok"),
        "local_only": ("本機 7B", "local"),
        "local_draft_then_grok_proofread": ("後備／已校對", "fallback"),
        "local_draft_unproofread": ("後備（未校對）", "fallback-unproofed"),
        "local_draft_unusable": ("後備失敗", "error"),
        "grok_refusal_local_failed": ("後備失敗", "error"),
        "guard_refuse": ("守衛已攔截", "guard"),
    }
    label, kind = mapping.get(path or "", ("", "unknown"))
    if path == "local_draft_unproofread" or proofread_refused:
        label = "後備（未校對）"
        kind = "fallback-unproofed"
        if path not in ("local_draft_unproofread", "local_draft_unusable", "grok_refusal_local_failed"):
            label, kind = mapping.get(path or "", (label, kind))
    used_fallback = path in {
        "local_draft_then_grok_proofread",
        "local_draft_unproofread",
        "local_draft_unusable",
        "grok_refusal_local_failed",
    }
    return {
        "label": label,
        "kind": kind,
        "used_fallback": used_fallback,
        "used_proofread": path == "local_draft_then_grok_proofread",
    }


def stage_seconds(stage: dict | None) -> float | None:
    if not stage or stage.get("skipped"):
        return None
    wall = stage.get("wall_s")
    if wall is None and stage.get("start_to_health_s") is not None:
        wall = stage.get("start_to_health_s")
    if wall is None:
        return None
    try:
        return round(float(wall), 2)
    except (TypeError, ValueError):
        return None


def public_stages(rec: dict) -> dict:
    stages = rec.get("stages") or {}
    out = {}
    for name in ("grok_write", "local_start", "local_draft", "grok_proofread"):
        st = stages.get(name) or {}
        out[name] = {
            "skipped": bool(st.get("skipped", name not in stages)),
            "reason": st.get("reason"),
            "wall_s": stage_seconds(st) if not st.get("skipped") else None,
            "classification": (st.get("classification") or {}).get("label")
            if isinstance(st.get("classification"), dict)
            else None,
        }
    return out


def touch_llama() -> None:
    global last_llama_activity
    last_llama_activity = time.time()


CHARACTER_STATE_PATHS = {
    "grok_only",
    "local_only",
    "local_draft_then_grok_proofread",
    "local_draft_unproofread",
}


def finalize_turn_output(rec: dict, case_dir: Path, t0: float, user_turn: str) -> dict:
    """Strip any sidecar, maybe merge hidden state and memory, then persist the visible text."""
    global scene_state, long_term_memory
    rec["total_s"] = round(time.perf_counter() - t0, 2)
    visible_no_choices, choices = strip_story_choices(rec.get("final_text") or "")
    visible, delta, memory_delta = ltm.strip_private_sidecars(visible_no_choices)
    rec["final_text"] = visible
    if choices:
        rec["story_choices"] = choices
    elif rec.get("play_style") == "story" and rec.get("path") in CHARACTER_STATE_PATHS:
        rec["story_choices"] = default_story_choices(len(history) // 2)
    if rec.get("path") in CHARACTER_STATE_PATHS:
        policy = meter_policy()
        previous = ss.clone_state(scene_state)
        scene_state = ss.merge_turn(
            scene_state,
            delta,
            committed_text=visible,
            user_turn=user_turn,
            band=policy["band"],
            age=policy["age"],
            nsfw_on=policy["nsfw_on"],
            look=policy["look"],
        )
        save_scene_state()
        long_term_memory = ltm.merge_memory(
            long_term_memory,
            memory_delta,
            user_turn=user_turn,
            scene_state=scene_state,
            character_id=_character_id(),
            band=policy["band"],
            age=policy["age"],
            nsfw_on=policy["nsfw_on"],
        )
        save_long_term_memory()
        rec["puppet"] = maybe_queue_puppet(previous, scene_state)
        try:
            pipe.write_json(case_dir / "scene_state.json", scene_state)
            if delta is not None:
                pipe.write_json(case_dir / "scene_state_delta.json", delta)
            pipe.write_json(case_dir / "long_term_memory.json", long_term_memory)
            if memory_delta is not None:
                pipe.write_json(case_dir / "memory_delta.json", memory_delta)
        except Exception:
            pass
    else:
        rec["puppet"] = public_puppet()
    pipe.write_text(case_dir / "final.txt", rec["final_text"])
    pipe.write_json(case_dir / "result.json", rec)
    return rec



def companion_opening_seen() -> bool:
    try:
        if not COMPANION_OPENING_FLAG.is_file():
            return False
        data = json.loads(COMPANION_OPENING_FLAG.read_text(encoding="utf-8"))
        return bool(isinstance(data, dict) and data.get("seen"))
    except (OSError, json.JSONDecodeError):
        return False


def mark_companion_opening_seen(seen: bool = True) -> None:
    COMPANION_OPENING_FLAG.parent.mkdir(parents=True, exist_ok=True)
    COMPANION_OPENING_FLAG.write_text(
        json.dumps({"seen": bool(seen), "updated_hkt": pipe.now_hkt()}, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


def companion_illustrated_opening() -> dict | None:
    if companion_opening_seen() or history:
        return None
    if not COMPANION_OPENING_FILE.is_file():
        return None
    try:
        raw = json.loads(COMPANION_OPENING_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(raw, dict):
        return None
    frames = []
    for item in raw.get("frames") or []:
        if not isinstance(item, dict):
            continue
        image = str(item.get("image") or "").strip()
        url = item.get("image_url") or (f"/static/story-openings/companion/{image}" if image else None)
        caption = str(item.get("caption") or "").strip()
        if not url and not caption:
            continue
        frames.append({
            "id": item.get("id") or Path(image).stem,
            "image": image,
            "image_url": url,
            "caption": caption,
        })
    if not frames:
        return None
    opening = {
        "id": raw.get("id") or "ward-night",
        "title": raw.get("title") or "林晚晴",
        "next_label": raw.get("next_label") or "下一頁",
        "start_label": raw.get("start_label") or "開始傾",
        "skip_label": raw.get("skip_label") or "跳過開場",
        "frames": frames,
    }
    chips = raw.get("suggest_chips")
    if isinstance(chips, list):
        opening["suggest_chips"] = [str(c).strip() for c in chips if str(c).strip()]
    return opening


def _blank_turn_rec(turn_id: str) -> dict:
    return {
        "turn_id": turn_id,
        "time_hkt": pipe.now_hkt(),
        "path": None,
        "stages": {},
        "guard": None,
        "final_text": "",
        "final_source": None,
        "proofread_refused": None,
        "unproofread_local_draft": False,
        "error": None,
        "live_nook_untouched": True,
        "writer": "grok",
        "streamed_text": "",
    }


def request_case_moment_still(case: dict, state: dict, visible_text: str, previous: dict | None = None) -> dict:
    """Queue a background still of the current moment. Never blocks the reply.

    If the image backend is down, keep the previous still and add a quiet message.
    """
    case_id = str((case or {}).get("id") or "")
    prev = previous or _still_view(case_id, (state or {}).get("display_image_id") or ce.act_image_id(case, state or {}))
    status = img.backend_status()
    if not status.get("ready"):
        out = dict(prev or {})
        out["ok"] = True
        out["kept_previous"] = True
        out["message"] = "出圖後備暫時用唔到，先留住而家呢幅。"
        return out
    image_id = "moment-" + time.strftime("%Y%m%d%H%M%S")
    dest = case_play.still_path(LOGS, case_id, image_id)
    if dest is None:
        out = dict(prev or {})
        out["message"] = "出圖後備暫時用唔到，先留住而家呢幅。"
        out["kept_previous"] = True
        return out
    prompt = ce.moment_image_prompt(case, state or {}, visible_text or "")
    result = img.enqueue_case_still(
        case_id=case_id,
        image_id=image_id,
        prompt=prompt,
        dest=dest,
        public_url=f"/api/case/stills/{case_id}/{image_id}.jpg",
    )
    if result.get("status") in {"unavailable", "error"} or (
        result.get("placeholder") and not result.get("job_id") and result.get("status") != "queued"
        and result.get("status") != "ready"
    ):
        # enqueue returns placeholder when backend is not ready
        if not result.get("job_id") and result.get("status") != "ready":
            out = dict(prev or {})
            out["ok"] = True
            out["kept_previous"] = True
            out["message"] = "出圖後備暫時用唔到，先留住而家呢幅。"
            return out
    if result.get("job_id"):
        with _still_guard:
            _still_jobs[f"{case_id}/{image_id}"] = str(result["job_id"])
    if isinstance(state, dict):
        state["display_image_id"] = image_id
    info = {
        "ok": True,
        "status": result.get("status") or "queued",
        "placeholder": True,
        "image_id": image_id,
        "image_url": prev.get("image_url") if prev else None,
        "next_url": f"/api/case/stills/{case_id}/{image_id}.jpg",
        "job_id": result.get("job_id"),
        "nsfw": False,
        "kept_previous": True,
        "message": "新一幕稍後補上。",
    }
    return info


def enqueue_companion_auto_still() -> dict:
    """Best-effort auto still after a companion turn. Does not raise."""
    settings = img.load_settings()
    if not settings.get("auto_image"):
        return {"ok": True, "skipped": True, "reason": "auto_image_off"}
    if not ident.has_anchor():
        return {"ok": True, "skipped": True, "reason": "needs_identity"}
    status = img.backend_status()
    if not status.get("ready"):
        return {
            "ok": True,
            "status": "unavailable",
            "kept_previous": True,
            "message": "出圖後備暫時用唔到，先留住而家呢幅。",
        }
    try:
        job = img.start_scene_job(
            hint="",
            history=list(history),
            cover=None,
            complete_cb=_on_scene_done,
            scene_state=dict(scene_state) if scene_state else None,
            mode="scene",
        )
    except Exception:
        return {
            "ok": True,
            "status": "unavailable",
            "kept_previous": True,
            "message": "出圖後備暫時用唔到，先留住而家呢幅。",
        }
    if job.get("status") == "unavailable":
        job = dict(job)
        job["kept_previous"] = True
        job["message"] = job.get("error") or "出圖後備暫時用唔到，先留住而家呢幅。"
    return job


def run_turn_events(user_turn: str, writer: str = "grok", play_style: str = "companion"):
    """Yield SSE-style event dicts, then a final _rec with the internal record."""
    global turn_counter
    t0 = time.perf_counter()
    turn_counter += 1
    turn_id = f"{time.strftime('%Y%m%d-%H%M%S')}-{turn_counter:03d}"
    case_dir = TURNS / turn_id
    case_dir.mkdir(parents=True, exist_ok=True)
    rec = _blank_turn_rec(turn_id)
    rec["writer"] = chat_stream.normalize_writer(writer)
    rec["play_style"] = "story" if play_style == "story" else "companion"

    hist_snapshot = list(history)
    pipe.write_text(case_dir / "user_turn.txt", user_turn)

    guard = pipe.guard_user_turn(user_turn)
    rec["guard"] = {k: v for k, v in guard.items() if k != "public_refusal" or guard["blocked"]}
    pipe.write_json(case_dir / "guard.json", rec["guard"])
    if guard["blocked"]:
        rec["path"] = "guard_refuse"
        rec["final_text"] = guard["public_refusal"]
        rec["final_source"] = "guard"
        rec["stages"]["grok_write"] = {"skipped": True, "reason": "guard_blocked"}
        rec["stages"]["local_draft"] = {"skipped": True, "reason": "guard_blocked"}
        rec["stages"]["grok_proofread"] = {"skipped": True, "reason": "guard_blocked"}
        finalize_turn_output(rec, case_dir, t0, user_turn)
        yield {"event": "delta", "data": {"text": rec["final_text"]}}
        payload = to_client(rec)
        payload["story_status"] = ststatus.companion_panel(scene_state)
        payload["writer"] = rec["writer"]
        payload["writers"] = chat_stream.public_writers()
        yield {"event": "story_status", "data": payload["story_status"]}
        yield {"event": "done", "data": payload}
        yield {"event": "_rec", "data": rec}
        return

    writer_user = build_writer_user(user_turn, hist_snapshot, play_style=rec["play_style"])
    pipe.write_text(case_dir / "grok_write_assembled_prompt.txt", writer_user)
    local_user = build_local_user(user_turn, hist_snapshot, play_style=rec["play_style"])

    def _proof_user(draft: str) -> str:
        return build_proofread_user(user_turn, draft, hist_snapshot)

    for ev in chat_stream.write_hybrid_turn(
        system=GROK_WRITER_SYS,
        writer_user=writer_user,
        local_system=LOCAL_WRITER_SYS,
        local_user=local_user,
        proof_system=GROK_PROOF_SYS,
        proof_user_fn=_proof_user,
        writer=rec["writer"],
        case_dir=case_dir,
        rec=rec,
        local_max_tokens=350,
        on_activity=touch_llama,
    ):
        yield ev

    finalize_turn_output(rec, case_dir, t0, user_turn)
    payload = to_client(rec)
    payload["story_status"] = ststatus.companion_panel(scene_state)
    payload["writer"] = rec.get("writer") or "grok"
    payload["writers"] = chat_stream.public_writers()
    payload["image"] = None
    yield {"event": "story_status", "data": payload["story_status"]}
    yield {"event": "done", "data": payload}
    yield {"event": "_rec", "data": rec}


def run_turn(user_turn: str, writer: str = "grok", play_style: str = "companion") -> dict:
    """One hybrid turn. Reuses pipeline guard / classify / Grok / local calls."""
    rec: dict = {}
    for ev in run_turn_events(user_turn, writer=writer, play_style=play_style):
        if ev.get("event") == "_rec":
            rec = ev.get("data") or {}
    return rec


def llama_status() -> dict:
    pid = pipe.local_pid()
    running = bool(pid and pipe.local_healthy())
    idle_for = None
    stop_in = None
    if running and last_llama_activity:
        idle_for = round(time.time() - last_llama_activity, 1)
        stop_in = max(0.0, round(IDLE_STOP_S - (time.time() - last_llama_activity), 1))
    elif running:
        stop_in = float(IDLE_STOP_S)
    return {
        "running": running,
        "pid": pid if running else None,
        "idle_for_s": idle_for,
        "idle_stop_in_s": stop_in,
        "idle_timeout_s": IDLE_STOP_S,
    }


def _download_status() -> dict:
    """Fresh strong-model download heartbeat written by ensure-strong-model.sh."""
    path = Path("/workspace/nook-local-llm-trial/logs/strong-download.status")
    tier_path = Path("/workspace/nook-local-llm-trial/logs/gpu-tier.json")
    gpu_tier = ""
    gpu_name = ""
    try:
        if tier_path.is_file():
            data = json.loads(tier_path.read_text(encoding="utf-8"))
            gpu_tier = str(data.get("tier") or "")
            gpu_name = str(data.get("gpuName") or "")
    except Exception:
        pass
    in_progress = False
    try:
        if path.is_file():
            age = time.time() - path.stat().st_mtime
            raw = path.read_text(encoding="utf-8").strip()
            state = raw.split()[0] if raw else ""
            if state == "downloading" and age < 120:
                in_progress = True
    except Exception:
        pass
    return {
        "gpuTier": gpu_tier,
        "gpuName": gpu_name,
        "downloadInProgress": in_progress,
    }


def public_status(account: dict | None = None) -> dict:
    account = account or gate.owner_account()
    if account.get("mode") == "case":
        return case_status(account)
    settings = img.load_settings()
    extra = _download_status()
    play_style = "story" if account.get("play_style") == "story" else "companion"
    return {
        "ok": True,
        "mode": "companion",
        "play_style": play_style,
        "can_switch_mode": True,
        "account_id": "owner",
        "character": "林晚晴",
        "scene": "頂樓 VIP 病房",
        "live_nook_untouched": True,
        "bind": f"{os.environ.get('NOOK_HYBRID_UI_HOST', DEFAULT_HOST)}:{int(os.environ.get('NOOK_HYBRID_UI_PORT', DEFAULT_PORT))}",
        "started_hkt": started_hkt,
        "time_hkt": pipe.now_hkt(),
        "history_turns": len(history),
        "llama": llama_status(),
        "image": img.backend_status(),
        "identity": ident.public_identity(),
        "settings": {k: settings[k] for k in ("nsfw", "auto_image", "cover", "style")},
        "puppet": public_puppet(),
        "busy": chat_lock.locked() or img.image_busy() or extra["downloadInProgress"],
        "story_status": ststatus.companion_panel(scene_state),
        "illustrated_opening": companion_illustrated_opening(),
        "writers": chat_stream.public_writers(),
        "writer": "grok",
        "xai_api": pipe.xai_key_present(),
        **extra,
    }



IME_ENGINES = (
    ("quick", "速成"),
    ("xkb:us::eng", "英文"),
    ("cangjie", "倉頡"),
)
IME_LABEL = {k: v for k, v in IME_ENGINES}


def _ime_env() -> dict:
    """Talk to the desktop IBus session (速成 / 英文 / 倉頡)."""
    env = os.environ.copy()
    display = env.get("DISPLAY") or ":19.0"
    if not display.startswith(":"):
        display = ":" + display
    env["DISPLAY"] = display
    num = display.split(":")[-1].split(".")[0]
    candidates = [Path(f"/tmp/xdg-runtime-box-{num}/bus")]
    candidates.extend(sorted(Path("/tmp").glob("xdg-runtime-box-*/bus")))
    for bus in candidates:
        if bus.exists():
            env["XDG_RUNTIME_DIR"] = str(bus.parent)
            env["DBUS_SESSION_BUS_ADDRESS"] = f"unix:path={bus}"
            break
    return env


def ime_current() -> dict:
    try:
        r = subprocess.run(
            ["ibus", "engine"],
            capture_output=True,
            text=True,
            timeout=2,
            env=_ime_env(),
        )
        engine = (r.stdout or "").strip()
        if not engine:
            return {
                "ok": False,
                "error": (r.stderr or "ibus returned empty").strip(),
                "engine": None,
                "label": "？",
            }
    except Exception as e:
        return {"ok": False, "error": str(e), "engine": None, "label": "？"}
    return {"ok": True, "engine": engine, "label": IME_LABEL.get(engine, engine)}


def ime_set(*, engine: str | None = None, cycle: bool = False) -> dict:
    cur = ime_current()
    if cycle or not engine:
        names = [e[0] for e in IME_ENGINES]
        idx = names.index(cur["engine"]) if cur.get("engine") in names else -1
        engine = names[(idx + 1) % len(names)]
    if engine not in IME_LABEL:
        return {"ok": False, "error": "unknown engine", **cur}
    r = subprocess.run(
        ["ibus", "engine", engine],
        capture_output=True,
        text=True,
        timeout=2,
        env=_ime_env(),
    )
    out = ime_current()
    if r.returncode != 0:
        out["ok"] = False
        out["error"] = (r.stderr or r.stdout or "ibus failed").strip()
        return out
    out["ok"] = True
    return out


def to_client(rec: dict) -> dict:
    badge = badge_for(rec.get("path"), rec.get("proofread_refused"))
    clean_text, _ = strip_story_choices(_visible_text(rec.get("final_text") or ""))
    out = {
        "ok": True,
        "turn_id": rec.get("turn_id"),
        "time_hkt": rec.get("time_hkt"),
        "text": clean_text,
        "path": rec.get("path"),
        "final_source": rec.get("final_source"),
        "badge": badge,
        "stages": public_stages(rec),
        "latency_total_s": rec.get("total_s"),
        "error": rec.get("error"),
        "llama": llama_status(),
        "live_nook_untouched": True,
        "puppet": rec.get("puppet") or public_puppet(),
    }
    if rec.get("story_choices"):
        out["story_choices"] = rec.get("story_choices")
    if rec.get("play_style"):
        out["play_style"] = rec.get("play_style")
    return out


def idle_watcher() -> None:
    """Stop llama-server after a short idle so ~8 GiB is not held."""
    while not shutdown_event.wait(15):
        try:
            if chat_lock.locked() or img.image_busy() or case_play.any_turn_busy():
                continue
            pid = pipe.local_pid()
            if not pid:
                continue
            if last_llama_activity and (time.time() - last_llama_activity) < IDLE_STOP_S:
                continue
            # If we never recorded activity but the process exists (leftover), stop it too
            # once the timeout has elapsed from watcher start via last_llama_activity=0
            # treated as "stop if already idle longer than timeout after first check window".
            if not last_llama_activity:
                # Give a just-started leftover one full idle window from now.
                touch_llama()
                continue
            print(
                f"[{pipe.now_hkt()}] llama idle > {IDLE_STOP_S}s, stopping to release RAM",
                flush=True,
            )
            pipe.stop_local()
        except Exception as e:
            print(f"idle watcher error: {e!r}", flush=True)


def cleanup_llama() -> None:
    try:
        if pipe.local_pid() or pipe.local_healthy():
            print("Stopping llama-server on UI shutdown...", flush=True)
            pipe.stop_local()
    except Exception as e:
        print(f"cleanup stop_local error: {e!r}", flush=True)


def _on_scene_done(job: dict) -> None:
    if not job.get("image_url"):
        return
    save_puppet_still(job)
    if job.get("mode") == "puppet":
        return
    with chat_lock:
        history.append(img.scene_history_item(job))
        save_history()


def _parse_multipart(content_type: str, body: bytes) -> tuple[bytes, str]:
    """Return (file_bytes, content_type) from a simple multipart POST."""
    ctype = (content_type or "").lower()
    if "multipart/form-data" not in ctype:
        return body, content_type
    bound = ""
    for part in ctype.split(";"):
        part = part.strip()
        if part.startswith("boundary="):
            bound = part.split("=", 1)[1].strip().strip('"')
            break
    if not bound:
        return b"", content_type
    marker = b"--" + bound.encode("utf-8")
    for chunk in body.split(marker):
        if b"Content-Disposition" not in chunk or b"filename=" not in chunk:
            continue
        header, _, data = chunk.partition(b"\r\n\r\n")
        if not data:
            header, _, data = chunk.partition(b"\n\n")
        data = data.rstrip(b"\r\n")
        if data.endswith(b"--"):
            data = data[:-2].rstrip(b"\r\n")
        inner_ct = "application/octet-stream"
        for line in header.decode("utf-8", errors="replace").splitlines():
            if line.lower().startswith("content-type:"):
                inner_ct = line.split(":", 1)[1].strip()
        return data, inner_ct
    return b"", content_type


def _still_view(case_id: str, image_id: str | None) -> dict:
    if not image_id:
        return {
            "ok": True,
            "status": "placeholder",
            "placeholder": True,
            "image_id": None,
            "image_url": None,
            "job_id": None,
            "nsfw": False,
        }
    url = f"/api/case/stills/{case_id}/{image_id}.jpg"
    dest = case_play.still_path(LOGS, case_id, image_id)
    if dest is not None and dest.is_file() and dest.stat().st_size > 0:
        return {
            "ok": True,
            "status": "ready",
            "placeholder": False,
            "image_id": image_id,
            "image_url": url,
            "job_id": None,
            "nsfw": False,
        }
    return {
        "ok": True,
        "status": "placeholder",
        "placeholder": True,
        "image_id": image_id,
        "image_url": None,
        "job_id": None,
        "nsfw": False,
    }


def request_case_still(case: dict, image_id: str | None) -> dict:
    """Return the shared still immediately. Generation, if any, stays off the request thread."""
    case_id = str((case or {}).get("id") or "")
    info = _still_view(case_id, image_id)
    if info.get("status") == "ready" or not image_id:
        return info
    # Moment stills are queued by request_case_moment_still with a
    # current-beat prompt. Do not start a second job with an empty act prompt.
    if str(image_id).startswith("moment-"):
        with _still_guard:
            existing = _still_jobs.get(f"{case_id}/{image_id}")
        if existing and existing != "pending":
            job = img.get_job(existing)
            if job and job.get("status") in {"queued", "running"}:
                info["status"] = job.get("status")
                info["job_id"] = existing
                info["placeholder"] = True
                return info
        info["status"] = "queued" if existing else "placeholder"
        info["placeholder"] = True
        return info
    key = f"{case_id}/{image_id}"
    with _still_guard:
        info = _still_view(case_id, image_id)
        if info.get("status") == "ready":
            return info
        existing = _still_jobs.get(key)
        if existing and existing != "pending":
            job = img.get_job(existing)
            if job and job.get("status") in {"queued", "running"}:
                info["status"] = job.get("status")
                info["job_id"] = existing
                info["placeholder"] = True
                return info
        if existing == "pending":
            info["status"] = "queued"
            info["placeholder"] = True
            return info
        _still_jobs[key] = "pending"

    def work() -> None:
        try:
            dest = case_play.still_path(LOGS, case_id, image_id or "")
            if dest is None:
                return
            result = img.enqueue_case_still(
                case_id=case_id,
                image_id=image_id or "",
                prompt=ce.image_prompt(case, image_id) or "",
                dest=dest,
                public_url=f"/api/case/stills/{case_id}/{image_id}.jpg",
            )
            with _still_guard:
                if result.get("job_id"):
                    _still_jobs[key] = str(result["job_id"])
                elif _still_jobs.get(key) == "pending":
                    _still_jobs.pop(key, None)
        except Exception:
            with _still_guard:
                if _still_jobs.get(key) == "pending":
                    _still_jobs.pop(key, None)

    threading.Thread(target=work, name=f"case-still-{image_id}", daemon=True).start()
    info["status"] = "placeholder"
    info["placeholder"] = True
    return info


def case_status(account: dict) -> dict:
    view = case_play.load_view(LOGS, account)
    case = case_play.case_for(account)
    still = request_case_still(case, view.get("image_id"))
    can_switch = bool(account.get("can_switch_mode"))
    pub = dict(view["public"] or {})
    if can_switch:
        pub["can_switch_mode"] = True
    return {
        "ok": True,
        "mode": "case",
        "can_switch_mode": can_switch,
        "account_id": account.get("id"),
        "nsfw": False,
        "live_nook_untouched": True,
        "character": (pub.get("case") or {}).get("title") or "",
        "scene": pub.get("act_title") or "",
        "history_turns": view.get("history_turns") or 0,
        "time_hkt": pipe.now_hkt(),
        "started_hkt": started_hkt,
        "settings": {
            "nsfw": False,
            "auto_image": bool(pub.get("auto_image", True)),
            "cover": True,
            "style": "",
        },
        "case_state": pub,
        "story_status": pub.get("story_status"),
        "illustrated_opening": pub.get("illustrated_opening"),
        "writers": chat_stream.public_writers(),
        "writer": "grok",
        "xai_api": pipe.xai_key_present(),
        "still": still,
        "busy": case_play.turn_busy(LOGS, account.get("id") or "") or img.image_busy(),
        "llama": llama_status(),
    }


def _case_history_body(account: dict) -> dict:
    body = case_play.history_public(LOGS, account)
    for item in body.get("messages") or []:
        if item.get("role") == "assistant" and item.get("path"):
            item["badge"] = badge_for(item.get("path"), None)
    return body


def _case_body_from_rec(rec: dict, settled: dict, still: dict) -> dict:
    return {
        "ok": True,
        "turn_id": rec.get("turn_id"),
        "time_hkt": rec.get("time_hkt"),
        "text": settled["text"],
        "path": rec.get("path"),
        "final_source": rec.get("final_source"),
        "badge": badge_for(rec.get("path"), rec.get("proofread_refused")),
        "stages": public_stages(rec),
        "latency_total_s": rec.get("total_s"),
        "error": rec.get("error"),
        "nsfw": False,
        "mode": "case",
        "live_nook_untouched": True,
        "case_state": settled["public"],
        "story_status": (settled["public"] or {}).get("story_status"),
        "still": still,
        "act_changed": settled.get("act_changed"),
        "writer": rec.get("writer") or "grok",
        "writers": chat_stream.public_writers(),
    }


def run_case_turn_events(account: dict, user_turn: str, writer: str = "grok"):
    """Yield SSE events for one case turn. The last _result holds (code, body, rec)."""
    global turn_counter
    store = case_play.store_for(LOGS, account.get("id") or "")
    if not store.turn_lock.acquire(blocking=False):
        yield {"event": "error", "data": {"ok": False, "error": "上一輪仲處理緊，請稍等。"}}
        yield {"event": "_result", "data": (409, {"ok": False, "error": "上一輪仲處理緊，請稍等。"}, None)}
        return
    try:
        t0 = time.perf_counter()
        turn_counter += 1
        turn_id = f"{time.strftime('%Y%m%d-%H%M%S')}-{turn_counter:03d}"
        case_dir = TURNS / turn_id
        case_dir.mkdir(parents=True, exist_ok=True)
        rec = _blank_turn_rec(turn_id)
        rec["writer"] = chat_stream.normalize_writer(writer)
        pipe.write_text(case_dir / "user_turn.txt", user_turn)
        guard = pipe.guard_user_turn(user_turn)
        rec["guard"] = {k: v for k, v in guard.items() if k != "public_refusal" or guard["blocked"]}
        if guard["blocked"]:
            view = case_play.load_view(LOGS, account)
            body = {
                "ok": True,
                "text": guard["public_refusal"],
                "path": "guard_refuse",
                "badge": badge_for("guard_refuse", None),
                "nsfw": False,
                "mode": "case",
                "live_nook_untouched": True,
                "case_state": view["public"],
                "story_status": (view["public"] or {}).get("story_status"),
                "still": request_case_still(case_play.case_for(account), view.get("image_id")),
                "writer": rec["writer"],
                "writers": chat_stream.public_writers(),
            }
            yield {"event": "delta", "data": {"text": body["text"]}}
            if body.get("story_status"):
                yield {"event": "story_status", "data": body["story_status"]}
            yield {"event": "done", "data": body}
            yield {"event": "_result", "data": (200, body, rec)}
            return

        case = case_play.case_for(account)
        with store.data_lock:
            case_play.ensure(store, case)
            hist_snapshot = list(store.history)
            speaker = (store.state or {}).get("talking_to")
            system = case_system_prompt(case, store.state or {})
        writer_user = build_case_writer_user(user_turn, hist_snapshot, case)
        pipe.write_text(case_dir / "grok_write_assembled_prompt.txt", system + "\n\n" + writer_user)

        def _proof_user(draft: str) -> str:
            return build_case_proof_user(user_turn, draft, hist_snapshot, case)

        proof_system = system + "\n\n而家你做校對：保持同一個人物同全齡向，唔好改做另一個角色，唔好加真相。"
        for ev in chat_stream.write_hybrid_turn(
            system=system,
            writer_user=writer_user,
            local_system=system,
            local_user=writer_user,
            proof_system=proof_system,
            proof_user_fn=_proof_user,
            writer=rec["writer"],
            case_dir=case_dir,
            rec=rec,
            local_max_tokens=600,
            on_activity=touch_llama,
        ):
            yield ev

        settled = case_play.apply_model_text(
            store,
            case,
            user_turn,
            rec.get("final_text") or "",
            path=rec.get("path"),
            speaker=speaker,
            use_speaker=True,
        )
        rec["final_text"] = settled["text"]
        rec["total_s"] = round(time.perf_counter() - t0, 2)
        try:
            pipe.write_text(case_dir / "final.txt", settled["text"])
            pipe.write_json(case_dir / "result.json", {k: v for k, v in rec.items() if k != "guard"})
        except Exception:
            pass
        prev = request_case_still(case, settled.get("image_id") or (store.state or {}).get("display_image_id"))
        auto_on = bool((store.state or {}).get("auto_image", True))
        still = prev
        if auto_on and rec.get("path") != "guard_refuse":
            still = request_case_moment_still(case, store.state or {}, settled["text"], previous=prev)
            try:
                case_play.save_store(store)
            except Exception:
                pass
        body = _case_body_from_rec(rec, settled, still)
        if body.get("story_status"):
            yield {"event": "story_status", "data": body["story_status"]}
        yield {"event": "still", "data": still}
        yield {"event": "done", "data": body}
        yield {"event": "_result", "data": (200, body, rec)}
    except Exception as exc:
        traceback.print_exc()
        body = {
            "ok": False,
            "error": f"server error: {exc!r}",
            "live_nook_untouched": True,
            "nsfw": False,
        }
        yield {"event": "error", "data": body}
        yield {"event": "_result", "data": (500, body, None)}
    finally:
        store.turn_lock.release()


def run_case_turn(account: dict, user_turn: str, writer: str = "grok") -> tuple[int, dict]:
    """Hybrid writer for one case turn. Does not touch owner logs or puppet state."""
    code, body = 500, {"ok": False, "error": "no result", "live_nook_untouched": True, "nsfw": False}
    for ev in run_case_turn_events(account, user_turn, writer=writer):
        if ev.get("event") == "_result":
            code, body, _rec = ev.get("data")
    return code, body


class Handler(BaseHTTPRequestHandler):

    server_version = "NookHybridUI/1.0"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt: str, *args) -> None:
        sys.stderr.write(f"[{pipe.now_hkt()}] {self.address_string()} {fmt % args}\n")

    def _send(self, code: int, body: bytes, content_type: str, cache: bool = False) -> None:
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store" if not cache else "public, max-age=60")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def _send_json(self, code: int, obj: dict) -> None:
        data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self._send(code, data, "application/json; charset=utf-8")

    def _start_sse(self) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache, no-store")
        self.send_header("Connection", "keep-alive")
        self.send_header("X-Accel-Buffering", "no")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()

    def _write_sse(self, event: str, data=None) -> bool:
        try:
            self.wfile.write(chat_stream.format_sse(event, data))
            self.wfile.flush()
            return True
        except (BrokenPipeError, ConnectionResetError, OSError):
            return False

    def _serve_story_opening(self, path: str) -> bool:
        prefix = "/static/story-openings/"
        if not path.startswith(prefix):
            return False
        rest = path[len(prefix):]
        parts = rest.split("/")
        if len(parts) != 2:
            self._send_json(404, {"ok": False, "error": "找不到開場圖。"})
            return True
        folder, name = parts
        if folder not in {"sea-mist-inn", "companion"}:
            self._send_json(404, {"ok": False, "error": "找不到開場圖。"})
            return True
        if (not name) or (".." in name) or ("/" in name) or not name.endswith((".jpg", ".jpeg", ".png", ".webp")):
            self._send_json(404, {"ok": False, "error": "找不到開場圖。"})
            return True
        if any((not (c.isalnum() or c in "._-")) for c in name):
            self._send_json(404, {"ok": False, "error": "找不到開場圖。"})
            return True
        dest = (STATIC / "story-openings" / folder / name).resolve()
        root = (STATIC / "story-openings").resolve()
        if root not in dest.parents or not dest.is_file():
            self._send_json(404, {"ok": False, "error": "開場圖未準備好。"})
            return True
        suffix = dest.suffix.lower()
        ctype = "image/jpeg" if suffix in {".jpg", ".jpeg"} else ("image/png" if suffix == ".png" else "image/webp")
        self._send_file(dest, ctype)
        return True

    def _want_html(self) -> bool:
        accept = (self.headers.get("Accept") or "").lower()
        return "text/html" in accept or accept in ("", "*/*")

    def _redirect(self, location: str) -> None:
        body = b""
        self.send_response(302)
        self.send_header("Location", location)
        self.send_header("Content-Length", "0")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()

    def _need_login(self) -> bool:
        return gate.is_tunnel_request(self) and not gate.authorized(self)

    def _owner_mode_cookie(self) -> str:
        raw = self.headers.get("Cookie") or ""
        for part in raw.split(";"):
            k, sep, v = part.strip().partition("=")
            if sep and k.strip() == "nook_owner_mode":
                val = v.strip().lower()
                if val in {"companion", "story", "case"}:
                    return val
        return "companion"

    def _base_account(self) -> dict:
        return gate.account_for_handler(self)

    def _account(self) -> dict:
        base = self._base_account()
        if base.get("id") != "owner" or base.get("mode") == "invalid":
            return base
        mode = self._owner_mode_cookie()
        if mode == "case":
            return {
                "id": "owner-case",
                "label": "主人（查案）",
                "mode": "case",
                "case_id": "sea-mist-inn",
                "nsfw": False,
                "can_switch_mode": True,
            }
        out = dict(base)
        out["play_style"] = "story" if mode == "story" else "companion"
        out["can_switch_mode"] = True
        return out

    def _reject_invalid(self) -> bool:
        if self._base_account().get("mode") != "invalid":
            return False
        path = urlparse(self.path).path
        if path.startswith("/api/") or not self._want_html():
            self._send_json(401, {"ok": False, "error": "需要通行碼", "login": "/login"})
        else:
            self._redirect("/login")
        return True

    def _require_case(self, account: dict) -> bool:
        if account.get("mode") == "case":
            return True
        self._send_json(404, {"ok": False, "error": "呢個戶口冇有案件。"})
        return False

    def _serve_case_still(self, path: str) -> bool:
        prefix = "/api/case/stills/"
        if not path.startswith(prefix):
            return False
        parts = path[len(prefix):].split("/")
        if len(parts) != 2 or not parts[1].endswith(".jpg"):
            self._send_json(404, {"ok": False, "error": "找不到呢幅場面圖。"})
            return True
        case_id, image_id = parts[0], parts[1][:-4]
        try:
            case = ce.load_case(case_play.safe_case_id(case_id))
        except (OSError, ValueError):
            self._send_json(404, {"ok": False, "error": "找不到呢幅場面圖。"})
            return True
        known = set((case.get("images") or {}) or [])
        moment = image_id.startswith("moment-")
        if case.get("id") != case_id or (image_id not in known and not moment):
            self._send_json(404, {"ok": False, "error": "找不到呢幅場面圖。"})
            return True
        dest = case_play.still_path(LOGS, case_id, image_id)
        if dest is None or not dest.is_file():
            self._send_json(404, {"ok": False, "error": "場面圖未準備好。"})
            return True
        self._send_file(dest, "image/jpeg")
        return True

    def _send_file(self, path: Path, content_type: str) -> None:
        data = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "private, max-age=60")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(data)

    def _handle_image_get(self, path: str, account: dict | None = None) -> bool:
        account = account or gate.owner_account()
        if account.get("mode") == "case":
            if path == "/api/settings":
                self._send_json(200, case_play.forced_settings())
                return True
            if (
                path.startswith("/api/identity")
                or path.startswith("/api/scene-images/")
                or path.startswith("/api/image/")
            ):
                self._send_json(403, {"ok": False, "error": "呢個示範冇有呢張圖。", "nsfw": False})
                return True
        if path == "/api/settings":
            self._send_json(200, img.public_settings())
            return True
        if path == "/api/identity":
            body = ident.public_identity()
            body["candidates"] = ident.list_candidates()
            self._send_json(200, body)
            return True
        if path == "/api/identity/portrait.jpg":
            f = ident.portrait_file()
            if not f.is_file():
                self._send_json(404, {"ok": False, "error": "尚未揀定樣貌。"})
                return True
            self._send_file(f, "image/jpeg")
            return True
        if path == "/api/identity/sheet.jpg":
            f = ident.sheet_file()
            if not f.is_file():
                self._send_json(404, {"ok": False, "error": "尚未有身份表。"})
                return True
            self._send_file(f, "image/jpeg")
            return True
        if path.startswith("/api/identity/candidates/") and path.endswith(".jpg"):
            cid = path.rsplit("/", 1)[-1][:-4]
            f = ident.candidate_file(cid)
            if f is None:
                self._send_json(404, {"ok": False, "error": "找不到呢幅候選圖。"})
                return True
            self._send_file(f, "image/jpeg")
            return True
        if path.startswith("/api/image/jobs/"):
            job_id = path.rsplit("/", 1)[-1]
            job = img.get_job(job_id)
            if not job:
                self._send_json(404, {"ok": False, "error": "找不到呢個出圖工作。"})
                return True
            self._send_json(200, img.public_job(job))
            return True
        if path.startswith("/api/scene-images/") and path.endswith(".jpg"):
            job_id = path.rsplit("/", 1)[-1][:-4]
            f = img.scene_image_path(job_id)
            if f is None:
                self._send_json(404, {"ok": False, "error": "尚未有呢幅場面圖。"})
                return True
            self._send_file(f, "image/jpeg")
            return True
        return False

    def do_GET(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        if path == "/login":
            html = (STATIC / "login.html").read_bytes()
            self._send(200, html, "text/html; charset=utf-8")
            return
        if path == "/favicon.ico":
            self._send(204, b"", "image/x-icon")
            return
        if self._need_login():
            if path.startswith("/api/") or not self._want_html():
                self._send_json(401, {"ok": False, "error": "需要通行碼", "login": "/login"})
                return
            nxt = path if path.startswith("/") else "/"
            self._redirect("/login?next=" + nxt)
            return
        if self._reject_invalid():
            return
        account = self._account()
        case_mode = account.get("mode") == "case"
        if path in ("/", "/index.html"):
            if case_mode:
                self._redirect("/case")
                return
            html = (STATIC / "index.html").read_bytes()
            self._send(200, html, "text/html; charset=utf-8")
            return
        if path in ("/case", "/case.html"):
            if not case_mode:
                self._redirect("/")
                return
            html = (STATIC / "case.html").read_bytes()
            self._send(200, html, "text/html; charset=utf-8")
            return
        if path == "/api/status":
            self._send_json(200, public_status(account))
            return
        if path == "/api/writers":
            self._send_json(200, {
                "ok": True,
                "writers": chat_stream.public_writers(),
                "xai_api": pipe.xai_key_present(),
            })
            return
        if path == "/api/history":
            if case_mode:
                self._send_json(200, _case_history_body(account))
                return
            self._send_json(200, public_history())
            return
        if path == "/api/case":
            if not self._require_case(account):
                return
            view = case_play.load_view(LOGS, account)
            request_case_still(case_play.case_for(account), view.get("image_id"))
            pub = dict(view["public"] or {})
            if account.get("can_switch_mode"):
                pub["can_switch_mode"] = True
            self._send_json(200, pub)
            return
        if path == "/api/case/recap":
            if not self._require_case(account):
                return
            result = case_play.recap(LOGS, account)
            self._send_json(result["status"], result["body"])
            return
        if path == "/api/case/still":
            if not self._require_case(account):
                return
            view = case_play.load_view(LOGS, account)
            still = request_case_still(case_play.case_for(account), view.get("image_id"))
            self._send_json(200, still)
            return
        if self._serve_case_still(path):
            return
        if path == "/api/ime":
            self._send_json(200, ime_current())
            return
        if path == "/api/puppet":
            if case_mode:
                view = case_play.load_view(LOGS, account)
                self._send_json(200, request_case_still(case_play.case_for(account), view.get("image_id")))
                return
            self._send_json(200, public_puppet())
            return
        if self._serve_story_opening(path):
            return
        if path == "/static/puppet-placeholder.jpg":
            f = STATIC / "puppet-placeholder.jpg"
            if not f.is_file():
                self._send_json(404, {"ok": False, "error": "尚未有後備人偶圖。"})
                return
            self._send_file(f, "image/jpeg")
            return
        if self._handle_image_get(path, account):
            return
        self._send_json(404, {"ok": False, "error": "not found"})

    def do_POST(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        length = int(self.headers.get("Content-Length") or 0)
        if path == "/api/identity/upload":
            if length > 6 * 1024 * 1024:
                self._send_json(413, {"ok": False, "error": "檔案太大（上限 6MB）。"})
                return
            raw = self.rfile.read(length) if length else b""
            if self._need_login():
                self._send_json(401, {"ok": False, "error": "需要通行碼", "login": "/login"})
                return
            if self._reject_invalid():
                return
            if self._account().get("mode") == "case":
                self._send_json(403, {"ok": False, "error": "呢個示範冇有呢個身份。", "nsfw": False})
                return
            data, inner_ct = _parse_multipart(self.headers.get("Content-Type") or "", raw)
            as_sheet = "sheet=1" in (urlparse(self.path).query or "")
            result = ident.keep_upload(data, content_type=inner_ct, as_sheet=as_sheet)
            self._send_json(200 if result.get("ok") else 400, result)
            return
        if length > 32 * 1024:
            self._send_json(413, {"ok": False, "error": "payload too large"})
            return
        raw = self.rfile.read(length) if length else b"{}"
        try:
            payload = json.loads(raw.decode("utf-8") or "{}")
        except json.JSONDecodeError:
            self._send_json(400, {"ok": False, "error": "invalid json"})
            return
        if not isinstance(payload, dict):
            self._send_json(400, {"ok": False, "error": "invalid json object"})
            return

        if path == "/api/login":
            if gate.too_many_attempts(self):
                self._send_json(429, {"ok": False, "error": "嘗試次數太多，請稍後再試。"})
                return
            pin = payload.get("pin")
            account = gate.resolve_pin(pin) if isinstance(pin, str) else None
            if account is None:
                gate.record_attempt(self)
                self._send_json(403, {"ok": False, "error": "通行碼不正確"})
                return
            token = gate.issue_session(account["id"])
            body = json.dumps(
                {
                    "ok": True,
                    "mode": account.get("mode") or "companion",
                    "account_id": account["id"],
                },
                ensure_ascii=False,
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Set-Cookie", gate.cookie_header(token, gate.request_is_https(self)))
            self.end_headers()
            self.wfile.write(body)
            return

        if self._need_login():
            self._send_json(401, {"ok": False, "error": "需要通行碼", "login": "/login"})
            return
        if self._reject_invalid():
            return
        account = self._account()
        case_mode = account.get("mode") == "case"

        if path == "/api/mode":
            base = self._base_account()
            if base.get("id") != "owner":
                self._send_json(403, {"ok": False, "error": "呢個示範戶口只開放解謎模式。", "nsfw": False})
                return
            target = str(payload.get("mode") or "companion").strip().lower()
            if target not in {"companion", "story", "case"}:
                self._send_json(400, {"ok": False, "error": "未知嘅模式。"})
                return
            secure = "; Secure" if gate.request_is_https(self) else ""
            cookie = f"nook_owner_mode={target}; Path=/; HttpOnly; SameSite=Lax; Max-Age=2592000{secure}"
            dest = "/case" if target == "case" else "/"
            body = json.dumps(
                {
                    "ok": True,
                    "mode": "case" if target == "case" else "companion",
                    "play_style": target,
                    "redirect": dest,
                    "can_switch_mode": True,
                },
                ensure_ascii=False,
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Set-Cookie", cookie)
            self.end_headers()
            self.wfile.write(body)
            return

        if path == "/api/case/inspect":
            if not self._require_case(account):
                return
            spot_id = payload.get("spot_id")
            if not isinstance(spot_id, str) or not spot_id.strip():
                self._send_json(400, {"ok": False, "error": "請先揀一個要搜查嘅位置。"})
                return
            result = case_play.inspect(LOGS, account, spot_id.strip())
            if result["status"] == 200:
                if account.get("can_switch_mode") and isinstance(result["body"].get("state"), dict):
                    result["body"]["state"]["can_switch_mode"] = True
                result["body"]["still"] = request_case_still(
                    case_play.case_for(account), result["body"].get("image_id")
                )
            self._send_json(result["status"], result["body"])
            return

        if path == "/api/case/talk":
            if not self._require_case(account):
                return
            character_id = payload.get("character_id")
            if not isinstance(character_id, str) or not character_id.strip():
                self._send_json(400, {"ok": False, "error": "請先揀一個人。"})
                return
            result = case_play.talk(LOGS, account, character_id.strip())
            if result["status"] == 200:
                result["body"]["still"] = request_case_still(
                    case_play.case_for(account), result["body"].get("image_id")
                )
            self._send_json(result["status"], result["body"])
            return

        if path == "/api/case/accuse":
            if not self._require_case(account):
                return
            culprit_id = payload.get("culprit_id")
            explanation = payload.get("explanation")
            if not isinstance(culprit_id, str):
                self._send_json(400, {"ok": False, "error": "請先揀一個要指認嘅人。"})
                return
            if explanation is not None and not isinstance(explanation, str):
                self._send_json(400, {"ok": False, "error": "來龍去脈要係文字。"})
                return
            result = case_play.accuse(LOGS, account, culprit_id.strip(), explanation or "")
            if result["status"] == 200:
                result["body"]["still"] = request_case_still(
                    case_play.case_for(account), result["body"].get("image_id")
                )
            self._send_json(result["status"], result["body"])
            return

        if path in ("/api/case/opening-done", "/api/opening-done"):
            if case_mode:
                if not self._require_case(account):
                    return
                store = case_play.store_for(LOGS, account.get("id") or "")
                case = case_play.case_for(account)
                with store.data_lock:
                    case_play.ensure(store, case)
                    ce.mark_opening_seen(store.state or {})
                    case_play.save_store(store)
                    public = ce.public_state(case, store.state or {})
                self._send_json(200, {"ok": True, "opening_seen": True, "case_state": public, "story_status": public.get("story_status")})
                return
            mark_companion_opening_seen(True)
            self._send_json(200, {"ok": True, "opening_seen": True, "story_status": ststatus.companion_panel(scene_state)})
            return

        if path == "/api/case/auto-image":
            if not self._require_case(account):
                return
            enabled = bool(payload.get("auto_image")) if "auto_image" in payload else True
            store = case_play.store_for(LOGS, account.get("id") or "")
            case = case_play.case_for(account)
            with store.data_lock:
                case_play.ensure(store, case)
                ce.set_auto_image(store.state or {}, enabled)
                case_play.save_store(store)
                public = ce.public_state(case, store.state or {})
            self._send_json(200, {"ok": True, "auto_image": enabled, "case_state": public})
            return

        if path == "/api/case/still":
            if not self._require_case(account):
                return
            store = case_play.store_for(LOGS, account.get("id") or "")
            case = case_play.case_for(account)
            with store.data_lock:
                case_play.ensure(store, case)
                view = case_play.load_view(LOGS, account)
                prev = request_case_still(case, view.get("image_id"))
                last_text = ""
                for item in reversed(store.history or []):
                    if item.get("role") == "assistant" and item.get("text"):
                        last_text = item.get("text") or ""
                        break
                still = request_case_moment_still(case, store.state or {}, last_text, previous=prev)
                case_play.save_store(store)
            self._send_json(200, still)
            return

        if path == "/api/reset":
            if case_mode:
                result = case_play.reset_account(LOGS, account)
                if result["status"] == 200:
                    result["body"]["still"] = request_case_still(
                        case_play.case_for(account), result["body"].get("image_id")
                    )
                    result["body"]["time_hkt"] = pipe.now_hkt()
                self._send_json(result["status"], result["body"])
                return
            with chat_lock:
                archive_and_reset_session()
                history.clear()
                save_history()
                mark_companion_opening_seen(False)
            opening = companion_illustrated_opening()
            self._send_json(200, {
                "ok": True,
                "mode": "companion",
                "history_turns": 0,
                "time_hkt": pipe.now_hkt(),
                "illustrated_opening": opening,
                "story_status": ststatus.companion_panel(scene_state),
            })
            return

        if path == "/api/ime":
            engine = payload.get("engine")
            cycle = bool(payload.get("cycle"))
            if engine is not None and not isinstance(engine, str):
                self._send_json(400, {"ok": False, "error": "invalid engine"})
                return
            self._send_json(200, ime_set(engine=engine, cycle=cycle))
            return

        if path == "/api/settings":
            if case_mode:
                self._send_json(200, case_play.forced_settings())
                return
            allowed = {k: payload[k] for k in ("nsfw", "auto_image", "cover", "style") if k in payload}
            self._send_json(200, {"ok": True, **img.save_settings(allowed)})
            return

        if case_mode and path.startswith("/api/identity"):
            self._send_json(403, {"ok": False, "error": "呢個示範冇有呢個身份。", "nsfw": False})
            return

        if path == "/api/identity/keep":
            cid = (payload.get("candidate_id") or payload.get("id") or "").strip()
            if not cid:
                self._send_json(400, {"ok": False, "error": "請揀一幅候選圖。"})
                return
            result = ident.keep_candidate(cid)
            code = 200 if result.get("ok") and result.get("has_portrait") else 400
            if not result.get("has_portrait") and "error" not in result:
                result = {"ok": False, "error": result.get("error") or "找不到呢幅候選圖。"}
            self._send_json(code, result if "error" in result or result.get("ok") else result)
            return

        if path == "/api/identity/candidates":
            count = payload.get("count", 4)
            include_sheet = payload.get("include_sheet", True)
            job = img.start_candidate_job(count=count, include_sheet=include_sheet)
            code = 200 if job.get("job_id") or job.get("ok") else 503
            if job.get("status") == "unavailable":
                code = 503
            self._send_json(code, job)
            return

        if path == "/api/image":
            if case_mode:
                self._send_json(403, {"ok": False, "error": "呢個示範只會用固定場面圖。", "nsfw": False})
                return
            hint = (payload.get("hint") or payload.get("message") or payload.get("text") or "").strip()
            if len(hint) > 400:
                self._send_json(400, {"ok": False, "error": "出圖提示太長。"})
                return
            cover = payload.get("cover")
            mode = (payload.get("mode") or "scene").strip() or "scene"
            if mode not in {"scene", "puppet"}:
                mode = "scene"
            job = img.start_scene_job(
                hint=hint,
                history=list(history) if mode != "puppet" else [],
                cover=None if cover is None else bool(cover),
                complete_cb=_on_scene_done,
                scene_state=dict(scene_state) if scene_state else None,
                mode=mode,
            )
            if job.get("status") == "needs_identity":
                self._send_json(409, job)
                return
            if job.get("status") == "blocked":
                self._send_json(400, job)
                return
            if job.get("status") == "unavailable":
                self._send_json(503, job)
                return
            if not job.get("job_id"):
                self._send_json(500, job)
                return
            self._send_json(200, job)
            return

        if path != "/api/chat":
            self._send_json(404, {"ok": False, "error": "not found"})
            return

        message = (payload.get("message") or payload.get("text") or "").strip()
        if not message:
            self._send_json(400, {"ok": False, "error": "empty message"})
            return
        if len(message) > 4000:
            self._send_json(400, {"ok": False, "error": "message too long"})
            return
        writer = chat_stream.normalize_writer(payload.get("writer") or payload.get("model"))
        stream = chat_stream.wants_sse(dict(self.headers.items()), payload)

        if case_mode:
            try:
                if not stream:
                    code, body = run_case_turn(account, message, writer=writer)
                    self._send_json(code, body)
                    return
                self._start_sse()
                code, body = 200, None
                for ev in run_case_turn_events(account, message, writer=writer):
                    name = ev.get("event") or "message"
                    if name.startswith("_"):
                        if name == "_result":
                            code, body, _rec = ev.get("data")
                        continue
                    if name == "ping":
                        if not self._write_sse("ping"):
                            break
                        continue
                    if not self._write_sse(name, ev.get("data")):
                        break
                if body is None:
                    self._write_sse("error", {"ok": False, "error": "呢輪寫唔成，請稍後再試。"})
            except Exception as e:
                traceback.print_exc()
                if stream:
                    try:
                        self._write_sse("error", {"ok": False, "error": f"server error: {e!r}", "live_nook_untouched": True, "nsfw": False})
                    except Exception:
                        pass
                else:
                    self._send_json(
                        500,
                        {
                            "ok": False,
                            "error": f"server error: {e!r}",
                            "live_nook_untouched": True,
                            "nsfw": False,
                        },
                    )
            return

        play_style = str(payload.get("play_style") or account.get("play_style") or "companion").strip().lower()
        if play_style != "story":
            play_style = "companion"
        if not chat_lock.acquire(blocking=False):
            self._send_json(409, {"ok": False, "error": "上一輪仲處理緊，請稍等。"})
            return
        try:
            if not stream:
                rec = run_turn(message, writer=writer, play_style=play_style)
                if rec.get("path") != "guard_refuse" and rec.get("final_text"):
                    history.append({"role": "user", "text": message})
                    history.append(
                        {
                            "role": "assistant",
                            "text": _visible_text(rec.get("final_text") or ""),
                            "path": rec.get("path"),
                        }
                    )
                    save_history()
                payload_out = to_client(rec)
                payload_out["story_status"] = ststatus.companion_panel(scene_state)
                payload_out["writer"] = rec.get("writer") or writer
                payload_out["writers"] = chat_stream.public_writers()
                self._send_json(200, payload_out)
                return

            self._start_sse()
            rec = {}
            done_payload = None
            for ev in run_turn_events(message, writer=writer, play_style=play_style):
                name = ev.get("event") or "message"
                if name == "_rec":
                    rec = ev.get("data") or {}
                    continue
                if name.startswith("_"):
                    continue
                if name == "done":
                    done_payload = ev.get("data") or {}
                if name == "ping":
                    if not self._write_sse("ping"):
                        break
                    continue
                if not self._write_sse(name, ev.get("data")):
                    break
            if rec.get("path") != "guard_refuse" and rec.get("final_text"):
                history.append({"role": "user", "text": message})
                history.append(
                    {
                        "role": "assistant",
                        "text": _visible_text(rec.get("final_text") or ""),
                        "path": rec.get("path"),
                    }
                )
                save_history()
            if done_payload is None and rec:
                done_payload = to_client(rec)
                done_payload["story_status"] = ststatus.companion_panel(scene_state)
                self._write_sse("done", done_payload)
        except Exception as e:
            traceback.print_exc()
            if stream:
                try:
                    self._write_sse("error", {"ok": False, "error": f"server error: {e!r}", "live_nook_untouched": True})
                except Exception:
                    pass
            else:
                self._send_json(
                    500,
                    {
                        "ok": False,
                        "error": f"server error: {e!r}",
                        "live_nook_untouched": True,
                    },
                )
        finally:
            chat_lock.release()


def resolve_bind() -> tuple[str, int]:
    host = os.environ.get("NOOK_HYBRID_UI_HOST", DEFAULT_HOST).strip() or DEFAULT_HOST
    port = int(os.environ.get("NOOK_HYBRID_UI_PORT", DEFAULT_PORT))
    allow_public = os.environ.get("NOOK_HYBRID_UI_ALLOW_PUBLIC", "").strip().lower() in {"1", "true", "yes"}
    if host not in LOOPBACK and not allow_public:
        print(
            f"Refusing to bind non-loopback host {host!r}. This trial must stay on 127.0.0.1.",
            file=sys.stderr,
        )
        sys.exit(2)
    return host, port


def main() -> int:
    global started_hkt
    LOGS.mkdir(parents=True, exist_ok=True)
    TURNS.mkdir(parents=True, exist_ok=True)
    load_prompts()
    load_history_from_disk()
    gate.load_or_create_pin()
    started_hkt = pipe.now_hkt()
    host, port = resolve_bind()

    httpd = ThreadingHTTPServer((host, port), Handler)
    httpd.allow_reuse_address = True

    watcher = threading.Thread(target=idle_watcher, name="llama-idle-watcher", daemon=True)
    watcher.start()

    def _stop(*_a) -> None:
        shutdown_event.set()
        cleanup_llama()
        threading.Thread(target=httpd.shutdown, daemon=True).start()

    import signal

    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)

    print(
        f"Nook hybrid UI listening on http://{host}:{port}/  started {started_hkt}\n"
        "Live Nook is untouched. llama-server starts only on fallback.",
        flush=True,
    )
    try:
        httpd.serve_forever()
    finally:
        shutdown_event.set()
        cleanup_llama()
        httpd.server_close()
        print("UI server stopped.", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
