#!/usr/bin/env python3
"""Public story-status panel and sidecar parsing for the private trial.

The writer may append a <nook_status> JSON sidecar (or a "status" object
inside <nook_case>). This module parses, sanitizes, and merges it, and
renders a compact public panel. It is not a clone of any third-party
archive card: labels and layout belong to this original shell.
"""
from __future__ import annotations

import json
import re
from copy import deepcopy
from typing import Any

STATUS_RE = re.compile(r"<nook_status>\s*(.*?)\s*</nook_status>", re.S | re.I)
STATUS_OPEN_RE = re.compile(r"<nook_status>", re.I)

# Reader-facing field order. Values stay short; empty fields are omitted.
FIELD_LABELS = (
    ("location", "位置"),
    ("time", "時間"),
    ("condition", "狀況"),
    ("items", "隨身"),
    ("abilities", "能力"),
    ("relations", "關係"),
    ("schedule", "行程"),
)

TEXT_KEYS = ("location", "time", "condition", "schedule")
LIST_KEYS = ("items", "abilities")
TEXT_MAX = 80
LIST_MAX_ITEMS = 6
ITEM_MAX = 40
REL_MAX = 6
REL_NOTE_MAX = 48
NAME_MAX = 24

COMPANION_PANEL_TITLE = "現場手記"
CASE_PANEL_TITLE = "查案手記"

RELATION_STAGE_LABELS = {
    "professional-care": "護理關係",
    "warming": "逐漸熟絡",
    "trusted": "已有信任",
    "intimate-adult": "親密（成人）",
}

DEFAULT_COMPANION = {
    "location": "醫院頂樓 VIP 病房",
    "time": "夜深",
    "condition": "",
    "items": [],
    "abilities": [],
    "relations": [{"name": "林晚晴", "note": "當值護士"}],
    "schedule": "",
}

DEFAULT_CASE = {
    "location": "海霧莊大廳",
    "time": "慈善音樂會前一晚，約晚上九時過後",
    "condition": "山路封住，警方上唔到山",
    "items": [],
    "abilities": ["觀察", "問話"],
    "relations": [],
    "schedule": "聽第一輪說法",
}


def _clean_text(value: Any, limit: int) -> str:
    if value is None:
        return ""
    if not isinstance(value, (str, int, float)):
        return ""
    text = re.sub(r"\s+", " ", str(value)).strip()
    if len(text) > limit:
        text = text[:limit].rstrip()
    return text


def _clean_list(value: Any) -> list[str]:
    if value is None or value == "":
        return []
    if isinstance(value, str):
        parts = re.split(r"[,，、/|]", value)
    elif isinstance(value, list):
        parts = value
    else:
        return []
    out: list[str] = []
    for item in parts:
        text = _clean_text(item, ITEM_MAX)
        if text and text not in out:
            out.append(text)
        if len(out) >= LIST_MAX_ITEMS:
            break
    return out


def _clean_relations(value: Any) -> list[dict]:
    if value is None or value == "":
        return []
    raw: list[Any]
    if isinstance(value, dict):
        raw = [{"name": k, "note": v} for k, v in value.items()]
    elif isinstance(value, str):
        raw = [{"name": p, "note": ""} for p in re.split(r"[,，、]", value) if p.strip()]
    elif isinstance(value, list):
        raw = value
    else:
        return []
    out: list[dict] = []
    seen: set[str] = set()
    for item in raw:
        if isinstance(item, str):
            name, note = item, ""
        elif isinstance(item, dict):
            name = item.get("name") or item.get("who") or item.get("id") or ""
            note = item.get("note") or item.get("status") or item.get("relation") or ""
        else:
            continue
        name = _clean_text(name, NAME_MAX)
        note = _clean_text(note, REL_NOTE_MAX)
        if not name or name in seen:
            continue
        seen.add(name)
        out.append({"name": name, "note": note})
        if len(out) >= REL_MAX:
            break
    return out


def empty_ledger() -> dict:
    return {
        "location": "",
        "time": "",
        "condition": "",
        "items": [],
        "abilities": [],
        "relations": [],
        "schedule": "",
    }


def sanitize_ledger(raw: Any) -> dict:
    """Keep only known public panel fields. Unknown keys are dropped."""
    out = empty_ledger()
    if not isinstance(raw, dict):
        return out
    for key in TEXT_KEYS:
        if key in raw:
            out[key] = _clean_text(raw[key], TEXT_MAX)
    for key in LIST_KEYS:
        if key in raw:
            out[key] = _clean_list(raw[key])
    if "relations" in raw:
        out["relations"] = _clean_relations(raw["relations"])
    return out


def merge_ledger(base: dict | None, delta: dict | None) -> dict:
    """Overlay a sanitized delta. Empty strings leave the previous value;
    empty lists replace. Missing keys leave the previous value."""
    out = sanitize_ledger(base) if base else empty_ledger()
    if not isinstance(delta, dict):
        return out
    clean = sanitize_ledger(delta)
    for key in TEXT_KEYS:
        if key in delta and clean.get(key):
            out[key] = clean[key]
        elif key in delta and delta[key] in ("", None):
            # Explicit blank means "leave unchanged" so a partial sidecar
            # cannot wipe the panel.
            pass
    for key in LIST_KEYS:
        if key in delta:
            out[key] = clean[key]
    if "relations" in delta:
        out["relations"] = clean["relations"]
    return out


def parse_status_sidecar(text: str | None) -> tuple[str, dict | None]:
    """Strip <nook_status> from model text. Returns (visible, delta or None)."""
    raw = text or ""
    found: dict | None = None

    def _try_parse(blob: str) -> dict | None:
        blob = (blob or "").strip()
        if not blob:
            return None
        try:
            data = json.loads(blob)
        except json.JSONDecodeError:
            return None
        return data if isinstance(data, dict) else None

    def _repl(match: re.Match[str]) -> str:
        nonlocal found
        parsed = _try_parse(match.group(1))
        if parsed is not None:
            found = parsed
        return ""

    visible = STATUS_RE.sub(_repl, raw)
    if found is None and STATUS_OPEN_RE.search(visible):
        # Unclosed tag: drop from the opener to the end so bookkeeping
        # never leaks into the bubble.
        visible = STATUS_OPEN_RE.split(visible, 1)[0]
    visible = re.sub(r"\n{3,}", "\n\n", visible).strip()
    if found is None:
        return visible, None
    return visible, sanitize_ledger(found)


def extract_status_from_case_sidecar(sidecar: dict | None) -> dict | None:
    if not isinstance(sidecar, dict):
        return None
    blob = sidecar.get("status")
    if not isinstance(blob, dict):
        return None
    return sanitize_ledger(blob)


def ledger_from_scene_state(scene_state: dict | None) -> dict:
    """Companion panel from the existing hidden scene state."""
    out = dict(DEFAULT_COMPANION)
    if not isinstance(scene_state, dict):
        return sanitize_ledger(out)
    loc = _clean_text(scene_state.get("location"), TEXT_MAX)
    if loc:
        out["location"] = loc
    cond_parts = []
    for key in ("user_condition", "mood"):
        piece = _clean_text(scene_state.get(key), TEXT_MAX)
        if piece:
            cond_parts.append(piece)
    if cond_parts:
        out["condition"] = "；".join(cond_parts)[:TEXT_MAX]
    clothing = _clean_text(scene_state.get("clothing"), ITEM_MAX)
    pose = _clean_text(scene_state.get("pose_action"), ITEM_MAX)
    items = []
    if clothing:
        items.append(clothing)
    if pose:
        items.append(pose)
    if items:
        out["items"] = items[:LIST_MAX_ITEMS]
    stage = str(scene_state.get("relationship_stage") or "")
    stage_label = RELATION_STAGE_LABELS.get(stage, "")
    present = _clean_text(scene_state.get("who_present"), TEXT_MAX)
    rels = []
    if stage_label or present:
        rels.append({
            "name": "林晚晴",
            "note": "、".join(p for p in (stage_label, present) if p)[:REL_NOTE_MAX],
        })
    if rels:
        out["relations"] = rels
    beat = _clean_text(scene_state.get("unfinished_beat"), TEXT_MAX)
    if beat:
        out["schedule"] = beat
    return sanitize_ledger(out)


def default_case_ledger(case: dict | None) -> dict:
    out = dict(DEFAULT_CASE)
    setting = (case or {}).get("setting") or {}
    place = _clean_text(setting.get("place"), TEXT_MAX)
    time_s = _clean_text(setting.get("time"), TEXT_MAX)
    if place:
        out["location"] = place
    if time_s:
        out["time"] = time_s
    return sanitize_ledger(out)


def ledger_from_case(case: dict | None, state: dict | None) -> dict:
    """Case panel from stored ledger plus public progress (clues, act)."""
    base = default_case_ledger(case)
    stored = (state or {}).get("ledger") if isinstance(state, dict) else None
    out = merge_ledger(base, stored if isinstance(stored, dict) else None)
    act_title = ""
    if isinstance(state, dict) and case:
        act_id = state.get("act_id")
        for act in case.get("acts") or []:
            if act.get("id") == act_id:
                act_title = _clean_text(act.get("title"), TEXT_MAX)
                break
    if act_title and not (isinstance(stored, dict) and stored.get("schedule")):
        out["schedule"] = act_title
    clue_names: list[str] = []
    have = set((state or {}).get("clues") or []) if isinstance(state, dict) else set()
    for clue in (case or {}).get("clues") or []:
        if clue.get("id") in have and clue.get("name"):
            clue_names.append(_clean_text(clue.get("name"), ITEM_MAX))
    if clue_names:
        # Show discovered clues in 隨身 without wiping writer-set items.
        merged = list(out.get("items") or [])
        for name in clue_names:
            if name and name not in merged:
                merged.append(name)
        out["items"] = merged[:LIST_MAX_ITEMS]
    talking = (state or {}).get("talking_to") if isinstance(state, dict) else None
    if talking and not out.get("relations"):
        for ch in (case or {}).get("characters") or []:
            if ch.get("id") == talking:
                out["relations"] = [{
                    "name": _clean_text(ch.get("name"), NAME_MAX),
                    "note": _clean_text(ch.get("role"), REL_NOTE_MAX),
                }]
                break
    return sanitize_ledger(out)


def public_panel(ledger: dict | None, *, title: str, ended: bool = False) -> dict:
    clean = sanitize_ledger(ledger)
    fields = []
    for key, label in FIELD_LABELS:
        value = clean.get(key)
        if key in LIST_KEYS:
            text = "、".join(value or [])
        elif key == "relations":
            parts = []
            for rel in value or []:
                name = rel.get("name") or ""
                note = rel.get("note") or ""
                parts.append(f"{name}（{note}）" if note else name)
            text = "、".join(parts)
        else:
            text = str(value or "").strip()
        if text:
            fields.append({"key": key, "label": label, "value": text})
    return {
        "ok": True,
        "title": title,
        "ended": bool(ended),
        "fields": fields,
        "ledger": clean,
    }


def companion_panel(scene_state: dict | None, extra: dict | None = None) -> dict:
    ledger = merge_ledger(ledger_from_scene_state(scene_state), extra)
    return public_panel(ledger, title=COMPANION_PANEL_TITLE)


def case_panel(case: dict | None, state: dict | None) -> dict:
    ledger = ledger_from_case(case, state)
    ended = bool((state or {}).get("ended")) if isinstance(state, dict) else False
    return public_panel(ledger, title=CASE_PANEL_TITLE, ended=ended)


def format_ledger_for_prompt(ledger: dict | None) -> str:
    clean = sanitize_ledger(ledger)
    lines = ["[STORY_STATUS — 更新手記用；唔好讀出欄位名或把呢段寫入對白。]"]
    for key, label in FIELD_LABELS:
        value = clean.get(key)
        if key in LIST_KEYS:
            text = "、".join(value or []) or "（空）"
        elif key == "relations":
            parts = []
            for rel in value or []:
                name = rel.get("name") or ""
                note = rel.get("note") or ""
                parts.append(f"{name}：{note}" if note else name)
            text = "、".join(parts) or "（空）"
        else:
            text = str(value or "").strip() or "（空）"
        lines.append(f"{label}：{text}")
    return "\n".join(lines)
