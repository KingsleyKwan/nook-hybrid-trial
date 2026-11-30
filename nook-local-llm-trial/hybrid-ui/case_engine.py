#!/usr/bin/env python3
"""SFW original mystery-case engine for demo PIN accounts.

The player may be addressed as 柯南, but the case, supporting cast, and
image prompts are original. Official Detective Conan plots, character
sheets, and costumes are not used. Never reveal the culprit in public
state or writer-visible fields until the case has ended.
"""
from __future__ import annotations

import json
import re
import time
from copy import deepcopy
from pathlib import Path
from typing import Any

import story_status as ststatus

CASES_DIR = Path(__file__).resolve().parent / "cases"

_WS = re.compile(r"\s+")


def _now() -> float:
    return time.time()


def load_case(case_id: str = "sea-mist-inn") -> dict:
    path = CASES_DIR / case_id / "case.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    if not data.get("id"):
        raise ValueError("case missing id")
    if data.get("nsfw") is True or (data.get("rating") or "").lower() == "nsfw":
        raise ValueError("demo case must be SFW")
    return data


def _acts(case: dict) -> list[dict]:
    return list(case.get("acts") or [])


def _act_by_id(case: dict, act_id: str) -> dict | None:
    for act in _acts(case):
        if act.get("id") == act_id:
            return act
    return None


def _trigger(case: dict) -> tuple[int, int]:
    spec = case.get("act_trigger") or {}
    turns = int(spec.get("user_turns") or 6)
    seconds = int(spec.get("seconds") or 480)
    return max(1, turns), max(30, seconds)


def new_state(case: dict | None = None, now: float | None = None) -> dict:
    case = case or load_case()
    acts = _acts(case)
    if not acts:
        raise ValueError("case has no acts")
    first = acts[0]
    t = now if now is not None else _now()
    return {
        "case_id": case["id"],
        "act_id": first["id"],
        "act_index": int(first.get("index") or 1),
        "act_entered_at": t,
        "user_turns_in_act": 0,
        "talking_to": None,
        "clues": [],
        "branches": [],
        "ended": False,
        "cleared": False,
        "ending": None,
        "accusation": None,
        "found_points": [],
        "nsfw": False,
        "ledger": ststatus.default_case_ledger(case),
        "opening_seen": False,
        "auto_image": True,
        "display_image_id": first.get("image_id"),
    }


def public_case(case: dict) -> dict:
    """Safe case payload: no culprit, truth, or private briefs."""
    chars = []
    for ch in case.get("characters") or []:
        chars.append({
            "id": ch.get("id"),
            "name": ch.get("name"),
            "age": ch.get("age"),
            "role": ch.get("role"),
            "public_brief": ch.get("public_brief") or "",
            "opening_line": ch.get("opening_line") or "",
        })
    acts = []
    for act in _acts(case):
        acts.append({
            "id": act.get("id"),
            "index": act.get("index"),
            "title": act.get("title"),
            "allow_accuse": bool(act.get("allow_accuse") or act.get("is_final")),
            "is_final": bool(act.get("is_final")),
        })
    player = case.get("player") or {}
    return {
        "id": case.get("id"),
        "title": case.get("title"),
        "subtitle": case.get("subtitle"),
        "rating": "sfw",
        "nsfw": False,
        "player": {
            "id": "player",
            "name": player.get("name") or "偵探",
            "role": player.get("role") or "",
        },
        "setting": case.get("setting") or {},
        "victim": {
            "id": (case.get("victim") or {}).get("id"),
            "name": (case.get("victim") or {}).get("name"),
            "brief": (case.get("victim") or {}).get("brief"),
        },
        "characters": chars,
        "acts": acts,
        "act_trigger": case.get("act_trigger") or {},
    }


def public_state(case: dict, state: dict) -> dict:
    act = _act_by_id(case, state.get("act_id") or "") or {}
    clues_out = []
    have = set(state.get("clues") or [])
    for clue in case.get("clues") or []:
        if clue.get("id") in have:
            clues_out.append({
                "id": clue.get("id"),
                "name": clue.get("name"),
                "detail": clue.get("detail"),
            })
    branches_out = []
    have_b = set(state.get("branches") or [])
    for br in case.get("branches") or []:
        if br.get("id") in have_b:
            branches_out.append({
                "id": br.get("id"),
                "title": br.get("title"),
                "note": br.get("note"),
            })
    payload = {
        "ok": True,
        "mode": "case",
        "nsfw": False,
        "case": public_case(case),
        "act_id": state.get("act_id"),
        "act_index": state.get("act_index"),
        "act_title": act.get("title") or "",
        "allow_accuse": bool(act.get("allow_accuse") or act.get("is_final") or state.get("ended")),
        "is_final": bool(act.get("is_final")),
        "talking_to": state.get("talking_to"),
        "clues": clues_out,
        "branches": branches_out,
        "ended": bool(state.get("ended")),
        "cleared": bool(state.get("cleared")),
        "ending": state.get("ending"),
        "user_turns_in_act": int(state.get("user_turns_in_act") or 0),
        "story_status": ststatus.case_panel(case, state),
        "opening_seen": bool(state.get("opening_seen")),
        "illustrated_opening": public_illustrated_opening(case, state),
        "auto_image": bool(state.get("auto_image", True)),
    }
    if state.get("ended"):
        payload["recap"] = recap(case, state)
    return payload


def current_act(case: dict, state: dict) -> dict:
    return _act_by_id(case, state.get("act_id") or "") or {}


def act_narration(case: dict, state: dict) -> str:
    return str(current_act(case, state).get("narration") or "").strip()


def act_image_id(case: dict, state: dict) -> str | None:
    ended = state.get("ended")
    if ended and state.get("cleared"):
        return "ending-clear"
    if ended:
        return "ending-unsolved"
    return current_act(case, state).get("image_id")


def character(case: dict, char_id: str | None) -> dict | None:
    if not char_id:
        return None
    for ch in case.get("characters") or []:
        if ch.get("id") == char_id:
            return ch
    return None


def select_character(case: dict, state: dict, char_id: str) -> dict:
    if state.get("ended"):
        return state
    if not character(case, char_id):
        raise ValueError("找不到呢個角色。")
    state["talking_to"] = char_id
    return state


def _advance(case: dict, state: dict, now: float) -> dict | None:
    """Move to the next act if any. Returns the new act or None."""
    if state.get("ended"):
        return None
    acts = _acts(case)
    idx = next((i for i, a in enumerate(acts) if a.get("id") == state.get("act_id")), 0)
    if idx >= len(acts) - 1:
        # Already on the last act: time/turns do not auto-accuse.
        return None
    nxt = acts[idx + 1]
    state["act_id"] = nxt["id"]
    state["act_index"] = int(nxt.get("index") or (idx + 2))
    state["act_entered_at"] = now
    state["user_turns_in_act"] = 0
    return nxt


def maybe_advance(case: dict, state: dict, now: float | None = None) -> dict | None:
    if state.get("ended"):
        return None
    now = now if now is not None else _now()
    turns_need, secs_need = _trigger(case)
    entered = float(state.get("act_entered_at") or now)
    turns = int(state.get("user_turns_in_act") or 0)
    if turns >= turns_need or (now - entered) >= secs_need:
        return _advance(case, state, now)
    return None


def on_user_turn(case: dict, state: dict, now: float | None = None) -> dict | None:
    if state.get("ended"):
        return None
    now = now if now is not None else _now()
    state["user_turns_in_act"] = int(state.get("user_turns_in_act") or 0) + 1
    return maybe_advance(case, state, now)


def discover_clue(case: dict, state: dict, clue_id: str) -> bool:
    if state.get("ended"):
        return False
    known = {c.get("id") for c in (case.get("clues") or [])}
    if clue_id not in known:
        return False
    clues = list(state.get("clues") or [])
    if clue_id in clues:
        return False
    clues.append(clue_id)
    state["clues"] = clues
    return True


def trigger_branch(case: dict, state: dict, branch_id: str) -> dict | None:
    if state.get("ended"):
        return None
    br = next((b for b in (case.get("branches") or []) if b.get("id") == branch_id), None)
    if not br:
        return None
    have = list(state.get("branches") or [])
    if branch_id not in have:
        have.append(branch_id)
        state["branches"] = have
    clue_id = br.get("unlock_clue")
    if clue_id:
        discover_clue(case, state, clue_id)
    return br


def _normalize(text: str) -> str:
    return _WS.sub("", (text or "").strip().lower())


def score_explanation(case: dict, explanation: str) -> list[str]:
    text = _normalize(explanation)
    found: list[str] = []
    for point in (case.get("win") or {}).get("require_points") or []:
        labels = [str(x) for x in (point.get("labels") or [])]
        if any(_normalize(lbl) and _normalize(lbl) in text for lbl in labels):
            found.append(str(point.get("id")))
    return found


def _char_name(case: dict, char_id: str) -> str:
    ch = character(case, char_id)
    return str((ch or {}).get("name") or char_id)


def accuse(case: dict, state: dict, culprit_id: str, explanation: str) -> dict:
    """Record a formal accusation. Allowed from act 4 (allow_accuse) onward."""
    if state.get("ended"):
        return {"ok": False, "error": "案件已經結束。", "state": state}
    act = current_act(case, state)
    if not (act.get("allow_accuse") or act.get("is_final")):
        return {"ok": False, "error": "而家仲未到提出完整推論嘅時候，再查多陣。", "state": state}
    culprit_id = (culprit_id or "").strip()
    if not character(case, culprit_id):
        return {"ok": False, "error": "請先揀一個要指認嘅人。", "state": state}
    points = score_explanation(case, explanation or "")
    win = case.get("win") or {}
    need = int(win.get("min_points") or 3)
    correct_id = win.get("require_culprit_id") or case.get("culprit_id")
    cleared = culprit_id == correct_id and len(points) >= need
    state["ended"] = True
    state["cleared"] = cleared
    state["ending"] = "clear" if cleared else "unsolved"
    state["found_points"] = points
    state["accusation"] = {
        "culprit_id": culprit_id,
        "culprit_name": _char_name(case, culprit_id),
        "explanation": (explanation or "").strip(),
        "points": points,
    }
    return {
        "ok": True,
        "cleared": cleared,
        "ending": state["ending"],
        "points": points,
        "state": state,
    }


def force_end_unsolved(case: dict, state: dict) -> dict:
    """If the final act lapses without a valid accusation, close as unsolved."""
    if state.get("ended"):
        return state
    act = current_act(case, state)
    if not act.get("is_final"):
        return state
    now = _now()
    turns_need, secs_need = _trigger(case)
    entered = float(state.get("act_entered_at") or now)
    turns = int(state.get("user_turns_in_act") or 0)
    if turns >= turns_need or (now - entered) >= secs_need:
        state["ended"] = True
        state["cleared"] = False
        state["ending"] = "unsolved"
    return state


def recap(case: dict, state: dict) -> dict:
    if not state.get("ended"):
        return {"available": False}
    intro = case.get("recap_intro_clear") if state.get("cleared") else case.get("recap_intro_fail")
    truth = case.get("truth") or {}
    found = set(state.get("clues") or [])
    clues = []
    for clue in case.get("clues") or []:
        clues.append({
            "id": clue.get("id"),
            "name": clue.get("name"),
            "detail": clue.get("detail"),
            "found": clue.get("id") in found,
        })
    have_b = set(state.get("branches") or [])
    branches = []
    for br in case.get("branches") or []:
        branches.append({
            "id": br.get("id"),
            "title": br.get("title"),
            "note": br.get("note"),
            "taken": br.get("id") in have_b,
        })
    return {
        "available": True,
        "cleared": bool(state.get("cleared")),
        "intro": intro or "",
        "title": case.get("title"),
        "culprit": truth.get("culprit"),
        "motive": truth.get("motive"),
        "method": truth.get("method"),
        "opportunity": truth.get("opportunity"),
        "timeline": list(truth.get("timeline") or []),
        "clues": clues,
        "branches": branches,
        "accusation": state.get("accusation"),
        "found_points": list(state.get("found_points") or []),
    }


def writer_private_inject(case: dict, state: dict) -> str:
    """Private instructions for the writer. Must not be shown in the bubble."""
    if state.get("ended"):
        return (
            "案件已結束。唔好再改結局，唔好鼓勵繼續查案。可以溫和地請玩家打開劇情回顧。"
        )
    act = current_act(case, state)
    ch = character(case, state.get("talking_to"))
    names = "、".join(c.get("name") for c in (case.get("characters") or []) if c.get("name"))
    clues = "、".join(
        c.get("name") for c in (case.get("clues") or []) if c.get("id") in set(state.get("clues") or [])
    ) or "（尚未記錄）"
    lines = [
        "你正在運行 SFW 原創閉室推理示範。禁止色情、禁止血腥虐待描寫。",
        f"玩家扮演少年偵探，對白裡可以叫佢「{(case.get('player') or {}).get('name') or '偵探'}」。",
        "案件同角色都係原創，唔好引入官方名偵探柯南角色、組織、或原作案手法。",
        f"目前情節：第 {state.get('act_index')} 幕「{act.get('title') or ''}」。",
        f"可對話人物：{names}。",
        f"玩家已掌握線索：{clues}。",
        "只以當前被選中嘅人物身份回答；冇選人就用簡短旁白請佢先揀一個人傾。",
        "唔可以承認或洩露真正兇手、閣樓手法、藥茶、收購合約等真相，除非玩家已經正式指認並且案件結束。",
        "可以按人物性格給出證詞、情緒、部分線索，甚至拒絕、說謊或迴避。",
        "唔好代替引擎跳到下一幕，唔好叫玩家「輸入指令」。玩家用自然對話提問。",
        "如果玩家提出明顯相關嘅搜查或安慰，可以在對白裡讓線索被發現，並在結尾附上一行 <nook_case>JSON</nook_case>，例如 {\"discover\":[\"cold_tea\"],\"branch\":\"letter\",\"status\":{\"location\":\"大廳\"}}。沒有新線索就不要加呢個標記。",
        "位置、時間、狀況、隨身、行程或關係若有變，請喺 <nook_case> 入面加 status 物件，或者另起一行 <nook_status>JSON</nook_status>。唔好把呢啲欄位讀出嚟。",
    ]
    if ch:
        lines.append(f"當前對象：{ch.get('name')}（{ch.get('role')}）。")
        lines.append("公開印象：" + str(ch.get("public_brief") or ""))
        lines.append("私下真實（絕對唔好照讀出嚟）：" + str(ch.get("private_brief") or ""))
    if act.get("allow_accuse") or act.get("is_final"):
        lines.append("而家已經可以接受正式指認，但仍然唔可以自己公布答案。")
    return "\n".join(lines)


_FENCE_RE = re.compile(r"<nook_case>\s*(\{.*?\})\s*</nook_case>", re.S)


def extract_case_sidecar(text: str) -> tuple[str, dict]:
    sidecar: dict[str, Any] = {}
    visible = text or ""

    def _keep(match: re.Match) -> str:
        nonlocal sidecar
        try:
            data = json.loads(match.group(1))
            if isinstance(data, dict):
                sidecar = data
        except json.JSONDecodeError:
            pass
        return ""

    visible = _FENCE_RE.sub(_keep, visible).strip()
    return visible, sidecar


def apply_sidecar(case: dict, state: dict, sidecar: dict | None) -> None:
    if not sidecar or state.get("ended"):
        return
    for clue_id in sidecar.get("discover") or []:
        if isinstance(clue_id, str):
            discover_clue(case, state, clue_id)
    branch = sidecar.get("branch")
    if isinstance(branch, str) and branch:
        trigger_branch(case, state, branch)
    status_delta = ststatus.extract_status_from_case_sidecar(sidecar)
    if status_delta:
        state["ledger"] = ststatus.merge_ledger(state.get("ledger"), status_delta)


def image_prompt(case: dict, image_id: str | None) -> str | None:
    if not image_id:
        return None
    item = (case.get("images") or {}).get(image_id) or {}
    prompt = (item.get("prompt") or "").strip()
    return prompt or None


def sanitize_state(raw: dict | None, case: dict) -> dict:
    base = new_state(case)
    if not isinstance(raw, dict):
        return base
    out = deepcopy(base)
    act = _act_by_id(case, str(raw.get("act_id") or ""))
    if act:
        out["act_id"] = act["id"]
        out["act_index"] = int(act.get("index") or out["act_index"])
    for key in ("act_entered_at", "user_turns_in_act"):
        try:
            if raw.get(key) is not None:
                out[key] = type(base[key])(raw[key])
        except (TypeError, ValueError):
            pass
    talking = raw.get("talking_to")
    if talking and character(case, talking):
        out["talking_to"] = talking
    known_c = {c.get("id") for c in (case.get("clues") or [])}
    out["clues"] = [c for c in (raw.get("clues") or []) if c in known_c]
    known_b = {b.get("id") for b in (case.get("branches") or [])}
    out["branches"] = [b for b in (raw.get("branches") or []) if b in known_b]
    out["ended"] = bool(raw.get("ended"))
    out["cleared"] = bool(raw.get("cleared")) and out["ended"]
    ending = raw.get("ending")
    out["ending"] = ending if ending in {"clear", "unsolved"} else ("clear" if out["cleared"] else ("unsolved" if out["ended"] else None))
    if isinstance(raw.get("accusation"), dict):
        out["accusation"] = raw["accusation"]
    if isinstance(raw.get("found_points"), list):
        out["found_points"] = [str(x) for x in raw["found_points"]]
    out["nsfw"] = False
    if isinstance(raw.get("ledger"), dict):
        out["ledger"] = ststatus.merge_ledger(ststatus.default_case_ledger(case), raw.get("ledger"))
    else:
        out["ledger"] = ststatus.default_case_ledger(case)
    out["opening_seen"] = bool(raw.get("opening_seen"))
    # Default ON for this trial unless explicitly turned off.
    if "auto_image" in raw:
        out["auto_image"] = bool(raw.get("auto_image"))
    else:
        out["auto_image"] = True
    display = raw.get("display_image_id")
    if isinstance(display, str) and display:
        out["display_image_id"] = display
    return out


def public_illustrated_opening(case: dict, state: dict | None) -> dict | None:
    """Return the original visual-novel prelude unless it has already been seen."""
    if isinstance(state, dict) and state.get("opening_seen"):
        return None
    raw = case.get("illustrated_opening") or case.get("opening_sequence") or {}
    if not isinstance(raw, dict):
        return None
    frames = []
    for item in raw.get("frames") or []:
        if not isinstance(item, dict):
            continue
        image = str(item.get("image") or item.get("file") or "").strip()
        caption = str(item.get("caption") or item.get("narration") or "").strip()
        if not image and not caption:
            continue
        frames.append({
            "id": item.get("id") or Path(image).stem or f"frame-{len(frames)+1}",
            "image": image,
            "image_url": item.get("image_url") or (f"/static/story-openings/{case.get('id')}/{image}" if image else None),
            "caption": caption,
        })
    if not frames:
        return None
    return {
        "id": raw.get("id") or "illustrated-opening",
        "title": raw.get("title") or case.get("title") or "",
        "next_label": raw.get("next_label") or "下一頁",
        "start_label": raw.get("start_label") or "開始傾",
        "skip_label": raw.get("skip_label") or "略過開場",
        "frames": frames,
    }


def mark_opening_seen(state: dict) -> dict:
    state["opening_seen"] = True
    return state


def set_auto_image(state: dict, enabled: bool) -> dict:
    state["auto_image"] = bool(enabled)
    return state


def apply_status_text(case: dict, state: dict, visible_and_sidecar_text: str) -> str:
    """Strip a trailing <nook_status> and merge it into the ledger. Returns visible text."""
    visible, delta = ststatus.parse_status_sidecar(visible_and_sidecar_text)
    if delta:
        state["ledger"] = ststatus.merge_ledger(state.get("ledger"), delta)
    return visible


def moment_image_prompt(case: dict, state: dict, visible_text: str) -> str:
    """A short SFW scene prompt for the current moment, not a cloned composition."""
    ledger = ststatus.ledger_from_case(case, state)
    loc = ledger.get("location") or "cliffside inn interior"
    time_s = ledger.get("time") or "rainy night"
    cond = ledger.get("condition") or ""
    talking = None
    if state.get("talking_to"):
        talking = character(case, state.get("talking_to"))
    who = ""
    if talking:
        who = (talking.get("appearance_prompt") or talking.get("role") or talking.get("name") or "").strip()
    # Keep the prompt short and original; no licensed costumes. No gore.
    beat = " ".join(
        p for p in (
            "original SFW anime cinematic still, no official licensed characters, no gore, no blood, no corpse",
            f"location: {loc}",
            f"time: {time_s}",
            cond,
            who,
            "follow the current pose, clothing, and action implied by the latest dialogue",
            (visible_text or "")[:240],
        ) if p
    )
    return beat[:800]
