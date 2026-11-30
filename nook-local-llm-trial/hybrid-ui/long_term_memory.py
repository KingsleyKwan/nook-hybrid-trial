#!/usr/bin/env python3
"""Long-term (cross-scene) memory for the hybrid dialogue trial.

Short-term scene state (location, clothing, pose, unfinished beat, mood,
meters) lives in scene-state.json and is archived + reset on /api/reset.
This module stores a small list of selected facts that MUST survive a
new conversation: promises, preferences, key events, user corrections,
and a durable relationship_stage copy.

Hidden from the chat bubble. Injected as a compact private prompt block.
Updated from the same model write (a <nook_memory> sidecar, or a memory
object inside <nook_state>) — no second model call. Never recitable in
「呢個場面」 image prompts.
"""
from __future__ import annotations

import json
import re
from copy import deepcopy
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any

import scene_state as ss

HKT = timezone(timedelta(hours=8))

DEFAULT_CHARACTER = "lin_wanqing"
FACT_CAP = 12
FACT_MIN_LEN = 4
FACT_MAX_LEN = 160
ALLOWED_KINDS = ("preference", "promise", "event", "correction", "relationship")
KIND_ALIASES = {
    "pref": "preference",
    "喜好": "preference",
    "preference": "preference",
    "promise": "promise",
    "承諾": "promise",
    "界線": "promise",
    "event": "event",
    "事件": "event",
    "correction": "correction",
    "更正": "correction",
    "relationship": "relationship",
    "關係": "relationship",
}
CORRECTION_CUE_RE = re.compile(
    r"(記錯|記錯咗|記唔清|唔係咁|不是這樣|不是这样|我冇講過|我沒說過|更正|其實唔係|你記錯)"
)
SIDECAR_RE = re.compile(r"<nook_memory>\s*(.*?)\s*</nook_memory>", re.S | re.I)
SIDECAR_OPEN_RE = re.compile(r"<nook_memory>", re.I)
TRAILING_JSON_RE = re.compile(r"\n\s*(\{[\s\S]*\})\s*$")
MEMORY_TRAILING_KEYS = frozenset(
    {"add", "correct", "retract", "forget", "relationship_stage", "facts", "memory"}
)
JUNK_RE = re.compile(
    r"<(nook_state|nook_memory)\b"
    r"|\b(affection|embarrassment|arousal|好感度|興奮度)\b"
    r"|^\s*[\d.+\-]+\s*$",
    re.I,
)

MEMORY_BLOCK_HEADER = (
    "[LONG_TERM_MEMORY — private context; do not speak, paraphrase, or recap "
    "as dialogue or stage direction. Use only to stay consistent across scenes. "
    "Do not recite this list.]"
)

MEMORY_UPDATE_HINT = (
    "只喺真正記得住嘅新事、承諾、喜好、重要事件，或者玩家更正咗先前記憶時，"
    "先另起一行輸出恰好一個 <nook_memory>…JSON…</nook_memory>。"
    "無就唔好輸出呢個區塊。格式："
    '{"add":["…"],"correct":[{"from":"…","to":"…"}],"retract":["…"],'
    '"relationship_stage":"warming"}。'
    "唔好虛構記憶，唔好把而家位置、衣著、姿勢或數值當成跨場事實。"
    "區塊同內容永遠唔可以出現喺可見對白。"
)


def memory_file(logs_dir: Path, character_id: str = DEFAULT_CHARACTER) -> Path:
    cid = (character_id or DEFAULT_CHARACTER).strip() or DEFAULT_CHARACTER
    return Path(logs_dir) / "memory" / f"{cid}.json"


def default_memory(character_id: str = DEFAULT_CHARACTER) -> dict:
    return {
        "character_id": character_id or DEFAULT_CHARACTER,
        "relationship_stage": "",
        "facts": [],
        "updated_hkt": "",
    }


def clone_memory(memory: dict | None) -> dict:
    return deepcopy(memory) if isinstance(memory, dict) else default_memory()


def _now_hkt() -> str:
    return datetime.now(HKT).strftime("%Y-%m-%d %H:%M:%S")


def _clean_text(value: Any, limit: int = FACT_MAX_LEN) -> str | None:
    if value is None:
        return ""
    if not isinstance(value, (str, int, float)):
        return None
    text = " ".join(str(value).split())
    if len(text) > limit:
        text = text[:limit].rstrip()
    return text


def _clean_kind(value: Any) -> str:
    text = str(value or "event").strip().lower()
    return KIND_ALIASES.get(text, text if text in ALLOWED_KINDS else "event")


def _fact_key(text: str) -> str:
    return re.sub(r"\s+", "", (text or "").strip().lower())


def _looks_like_junk(text: str) -> bool:
    if not text or len(text) < FACT_MIN_LEN:
        return True
    if JUNK_RE.search(text):
        return True
    return False


def _is_scene_echo(text: str, scene: dict | None) -> bool:
    if not isinstance(scene, dict):
        return False
    compact = _fact_key(text)
    if not compact:
        return True
    for key in ("location", "clothing", "pose_action", "mood", "unfinished_beat"):
        value = str(scene.get(key) or "").strip()
        if value and _fact_key(value) == compact:
            return True
    return False


def _normalize_fact(raw: Any, *, default_kind: str = "event") -> dict | None:
    if isinstance(raw, str):
        text = _clean_text(raw)
        kind = default_kind
    elif isinstance(raw, dict):
        text = _clean_text(raw.get("text") or raw.get("to") or raw.get("fact") or raw.get("value"))
        kind = _clean_kind(raw.get("kind") or default_kind)
    else:
        return None
    if not text or _looks_like_junk(text):
        return None
    return {"text": text, "kind": kind}


def _clean_stage(value: Any, *, band: str | None) -> str:
    stage = ss._clean_stage(value, band=band)  # noqa: SLF001 — shared stage vocabulary
    return stage or ""


def sanitize_memory(
    memory: dict | None,
    *,
    character_id: str = DEFAULT_CHARACTER,
    band: str | None = "大人",
    age: int | None = 28,
    nsfw_on: bool = False,
) -> dict:
    base = default_memory(character_id)
    if not isinstance(memory, dict):
        return base
    out = default_memory(str(memory.get("character_id") or character_id or DEFAULT_CHARACTER))
    stage = _clean_stage(memory.get("relationship_stage"), band=band)
    out["relationship_stage"] = stage
    facts: list[dict] = []
    seen: set[str] = set()
    for item in memory.get("facts") or []:
        fact = _normalize_fact(item)
        if not fact:
            continue
        # Arousal-like adult meters must never persist for kids/teens.
        if not ss.adult_meters_allowed(band, age, nsfw_on) and re.search(
            r"興奮|情慾|arousal", fact["text"], re.I
        ):
            continue
        key = _fact_key(fact["text"])
        if key in seen:
            continue
        seen.add(key)
        facts.append(fact)
        if len(facts) >= FACT_CAP:
            break
    out["facts"] = facts
    out["updated_hkt"] = str(memory.get("updated_hkt") or "")
    return out


def _drop_matching(facts: list[dict], query: str) -> list[dict]:
    needle = _fact_key(query)
    if not needle:
        return facts
    kept = []
    for fact in facts:
        key = _fact_key(fact.get("text") or "")
        if not key:
            continue
        if needle == key or needle in key or key in needle:
            continue
        kept.append(fact)
    return kept


def _append_fact(facts: list[dict], fact: dict) -> list[dict]:
    key = _fact_key(fact["text"])
    facts = [f for f in facts if _fact_key(f.get("text") or "") != key]
    facts.append(fact)
    if len(facts) <= FACT_CAP:
        return facts
    # Prefer keeping promises and corrections; drop oldest events first.
    protect = [f for f in facts if f.get("kind") in {"promise", "correction", "preference"}]
    rest = [f for f in facts if f.get("kind") not in {"promise", "correction", "preference"}]
    overflow = len(facts) - FACT_CAP
    if overflow > 0 and rest:
        rest = rest[overflow:]
        overflow = 0
    combined = protect + rest
    if len(combined) > FACT_CAP:
        combined = combined[-FACT_CAP:]
    return combined


def merge_memory(
    previous: dict | None,
    delta: dict | None,
    *,
    user_turn: str = "",
    scene_state: dict | None = None,
    character_id: str = DEFAULT_CHARACTER,
    band: str | None = "大人",
    age: int | None = 28,
    nsfw_on: bool = False,
) -> dict:
    current = sanitize_memory(
        previous, character_id=character_id, band=band, age=age, nsfw_on=nsfw_on
    )
    facts = list(current.get("facts") or [])
    changed = False

    payload = delta if isinstance(delta, dict) else {}
    if "memory" in payload and isinstance(payload.get("memory"), dict):
        payload = payload["memory"]

    for raw in payload.get("retract") or payload.get("forget") or []:
        text = _clean_text(raw.get("text") if isinstance(raw, dict) else raw)
        if text:
            new_facts = _drop_matching(facts, text)
            if len(new_facts) != len(facts):
                facts = new_facts
                changed = True

    for raw in payload.get("correct") or []:
        if isinstance(raw, dict):
            src = _clean_text(raw.get("from") or raw.get("old") or raw.get("text"))
            dst_fact = _normalize_fact(
                {"text": raw.get("to") or raw.get("new") or raw.get("text"), "kind": raw.get("kind") or "correction"},
                default_kind="correction",
            )
        elif isinstance(raw, str):
            src = raw
            dst_fact = _normalize_fact(raw, default_kind="correction")
        else:
            src, dst_fact = "", None
        if src:
            facts = _drop_matching(facts, src)
            changed = True
        if dst_fact and not _is_scene_echo(dst_fact["text"], scene_state):
            dst_fact["kind"] = "correction"
            facts = _append_fact(facts, dst_fact)
            changed = True

    for raw in payload.get("add") or payload.get("facts") or []:
        fact = _normalize_fact(raw)
        if not fact or _is_scene_echo(fact["text"], scene_state):
            continue
        if not ss.adult_meters_allowed(band, age, nsfw_on) and re.search(
            r"興奮|情慾|arousal", fact["text"], re.I
        ):
            continue
        facts = _append_fact(facts, fact)
        changed = True

    stage = _clean_stage(payload.get("relationship_stage"), band=band)
    if stage:
        current["relationship_stage"] = stage
        changed = True
    elif isinstance(scene_state, dict):
        scene_stage = _clean_stage(scene_state.get("relationship_stage"), band=band)
        if scene_stage and scene_stage != (current.get("relationship_stage") or ""):
            # Durable copy follows the live scene when it advances.
            current["relationship_stage"] = scene_stage
            changed = True

    # Prefer an in-conversation correction even if the sidecar missed it.
    if CORRECTION_CUE_RE.search(user_turn or ""):
        for fact in list(facts):
            key = fact.get("text") or ""
            if key and key in user_turn:
                # User mentioned a stored fact while correcting; drop the old wording.
                # A sidecar "add"/"correct" already inserted the replacement if any.
                facts = _drop_matching(facts, key)
                changed = True

    current["facts"] = facts
    if changed or not current.get("updated_hkt"):
        current["updated_hkt"] = _now_hkt()
    return sanitize_memory(
        current, character_id=character_id, band=band, age=age, nsfw_on=nsfw_on
    )


def extract_memory_delta(state_delta: dict | None, memory_delta: dict | None) -> dict | None:
    """Merge an explicit <nook_memory> block with any memory fields inside state."""
    combined: dict = {}
    for source in (state_delta, memory_delta):
        if not isinstance(source, dict):
            continue
        inner = source.get("memory") if isinstance(source.get("memory"), dict) else source
        for key in ("add", "correct", "retract", "forget", "facts", "relationship_stage"):
            if key in inner:
                combined[key] = inner[key]
    return combined or None


def strip_memory_sidecar(text: str | None) -> tuple[str, dict | None]:
    """Return (visible_prose, parsed_memory_delta_or_None). Always strips fences."""
    if not text:
        return "", None
    source = str(text)
    deltas: list[dict] = []

    def _try_parse(raw: str) -> dict | None:
        raw = (raw or "").strip()
        if not raw:
            return None
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            return None
        return data if isinstance(data, dict) else None

    def _repl(match: re.Match[str]) -> str:
        parsed = _try_parse(match.group(1))
        if parsed is not None:
            deltas.append(parsed)
        return ""

    visible = SIDECAR_RE.sub(_repl, source)
    open_match = None
    for match in SIDECAR_OPEN_RE.finditer(visible):
        open_match = match
    if open_match is not None:
        tail = visible[open_match.end() :]
        visible = visible[: open_match.start()]
        parsed = _try_parse(tail)
        if parsed is not None:
            deltas.append(parsed)
    visible = visible.strip()
    trail = TRAILING_JSON_RE.search(visible)
    if trail:
        parsed = _try_parse(trail.group(1))
        if parsed is not None and (set(parsed) & MEMORY_TRAILING_KEYS):
            deltas.append(parsed)
            visible = visible[: trail.start()].rstrip()
    delta = deltas[-1] if deltas else None
    return visible, delta


def strip_private_sidecars(text: str | None) -> tuple[str, dict | None, dict | None]:
    """Strip state then memory sidecars. Visible prose never keeps either fence."""
    visible, state_delta = ss.strip_state_sidecar(text or "")
    visible, memory_delta = strip_memory_sidecar(visible)
    # If the writer tucked memory fields inside <nook_state>, lift them out.
    lifted = extract_memory_delta(state_delta, memory_delta)
    return visible, state_delta, lifted


def format_memory_for_prompt(memory: dict | None) -> str:
    clean = sanitize_memory(memory) if memory else default_memory()
    stage = (clean.get("relationship_stage") or "").strip() or "尚未記錄"
    facts = clean.get("facts") or []
    lines = [f"跨場關係階段：{stage}"]
    if not facts:
        lines.append("尚未有跨場記憶。唔好虛構。")
    else:
        lines.append("記住嘅事（精選，唔好整段背出）：")
        kind_zh = {
            "preference": "喜好",
            "promise": "承諾",
            "event": "事件",
            "correction": "更正",
            "relationship": "關係",
        }
        for fact in facts:
            label = kind_zh.get(fact.get("kind") or "event", "事件")
            lines.append(f"- （{label}）{fact.get('text')}")
    return "\n".join(lines)


def private_memory_block(memory: dict | None) -> str:
    return MEMORY_BLOCK_HEADER + "\n" + format_memory_for_prompt(memory) + "\n" + MEMORY_UPDATE_HINT


def load_memory_file(
    path: Path,
    *,
    character_id: str = DEFAULT_CHARACTER,
    band: str | None = "大人",
    age: int | None = 28,
    nsfw_on: bool = False,
) -> dict:
    if not path.exists():
        return default_memory(character_id)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default_memory(character_id)
    if not isinstance(data, dict):
        return default_memory(character_id)
    return sanitize_memory(
        data, character_id=character_id, band=band, age=age, nsfw_on=nsfw_on
    )


def save_memory_file(path: Path, memory: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(memory, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)
