#!/usr/bin/env python3
"""Per-demo-account case session store.

Owner companion logs stay on the global history files. Each demo account
reads and writes only logs/accounts/<id>/history.json and case-state.json.
"""
from __future__ import annotations

import json
import re
import threading
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import case_engine as ce
import story_status as ststatus
import long_term_memory as ltm

HKT = timezone(timedelta(hours=8))
_TOKEN = re.compile(r"[A-Za-z0-9_-]{1,64}")
_FENCE_LEFTOVER = re.compile(r"</?\s*nook_(?:case|state|memory|status)\b[^>]*>", re.I)

_guard = threading.Lock()
_stores: dict[str, "CaseStore"] = {}


class CaseStore:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.history_path = root / "history.json"
        self.state_path = root / "case-state.json"
        self.data_lock = threading.Lock()
        self.turn_lock = threading.Lock()
        self.loaded = False
        self.history: list[dict] = []
        self.state: dict | None = None


def safe_account_id(account_id: str | None) -> str:
    cleaned = "".join(ch for ch in (account_id or "") if ch.isalnum() or ch in "-_")
    return (cleaned or "demo")[:64]


def safe_case_id(case_id: str | None) -> str:
    raw = (case_id or "").strip() or "sea-mist-inn"
    if not _TOKEN.fullmatch(raw):
        return "sea-mist-inn"
    path = ce.CASES_DIR / raw / "case.json"
    if not path.is_file():
        return "sea-mist-inn"
    return raw


def case_for(account: dict) -> dict:
    return ce.load_case(safe_case_id((account or {}).get("case_id")))


def store_for(logs: Path, account_id: str) -> CaseStore:
    aid = safe_account_id(account_id)
    root = (Path(logs) / "accounts" / aid).resolve()
    key = str(root)
    with _guard:
        store = _stores.get(key)
        if store is None:
            store = CaseStore(root)
            _stores[key] = store
        return store


def any_turn_busy() -> bool:
    with _guard:
        stores = list(_stores.values())
    return any(store.turn_lock.locked() for store in stores)


def turn_busy(logs: Path, account_id: str) -> bool:
    return store_for(logs, account_id).turn_lock.locked()


def still_path(logs: Path, case_id: str, image_id: str) -> Path | None:
    if not _TOKEN.fullmatch(case_id or "") or not _TOKEN.fullmatch(image_id or ""):
        return None
    root = (Path(logs) / "case-stills").resolve()
    dest = (root / case_id / f"{image_id}.jpg").resolve()
    if dest.parent.parent != root:
        return None
    return dest


def forced_settings() -> dict:
    return {
        "ok": True,
        "nsfw": False,
        "auto_image": False,
        "cover": True,
        "style": "",
        "styles": [],
    }


def strip_visible(text: str | None) -> tuple[str, dict]:
    """Drop case and companion fences. Sidecar is only the case JSON, if any."""
    visible, sidecar = ce.extract_case_sidecar(text or "")
    visible, _state_delta, _memory = ltm.strip_private_sidecars(visible)
    visible = _FENCE_LEFTOVER.sub("", visible)
    visible = re.sub(r"\n{3,}", "\n\n", visible).strip()
    return visible, sidecar if isinstance(sidecar, dict) else {}


def _stamp() -> str:
    return datetime.now(HKT).strftime("%Y%m%d-%H%M%S-%f")


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)


def _read_list(path: Path) -> list:
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    return data if isinstance(data, list) else []


def _read_obj(path: Path) -> dict | None:
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def _clean_message(raw: dict) -> dict | None:
    if not isinstance(raw, dict) or raw.get("role") not in {"user", "assistant", "scene"}:
        return None
    text, _sidecar = strip_visible(raw.get("text") or "")
    if not text and not raw.get("image_url"):
        return None
    item = {"role": raw.get("role"), "text": text}
    for key in ("kind", "character_id", "act_id", "path", "image_url", "job_id"):
        if raw.get(key) is not None:
            item[key] = raw.get(key)
    return item


def save_store(store: CaseStore) -> None:
    if store.state is None:
        return
    store.state["nsfw"] = False
    _atomic_write(
        store.history_path,
        json.dumps(store.history, ensure_ascii=False, indent=2) + "\n",
    )
    _atomic_write(
        store.state_path,
        json.dumps(store.state, ensure_ascii=False, indent=2) + "\n",
    )


def _append_narration(store: CaseStore, case: dict) -> str:
    state = store.state or {}
    act_id = state.get("act_id")
    for message in store.history:
        if (
            message.get("role") == "scene"
            and message.get("kind") == "narration"
            and message.get("act_id") == act_id
        ):
            return str(message.get("text") or "")
    text = ce.act_narration(case, state)
    if not text:
        return ""
    store.history.append(
        {"role": "scene", "kind": "narration", "act_id": act_id, "text": text}
    )
    return text


def _append_ending(store: CaseStore) -> None:
    if any(message.get("kind") == "ending" for message in store.history):
        return
    state = store.state or {}
    if state.get("accusation"):
        text = "你講完推論。可以打開劇情回顧。"
    else:
        text = "時間到咗。可以打開劇情回顧。"
    store.history.append(
        {
            "role": "scene",
            "kind": "ending",
            "act_id": state.get("act_id"),
            "text": text,
        }
    )


def ensure(store: CaseStore, case: dict) -> None:
    if store.loaded:
        return
    cleaned = []
    for raw in _read_list(store.history_path):
        item = _clean_message(raw) if isinstance(raw, dict) else None
        if item:
            cleaned.append(item)
    store.history = cleaned
    raw_state = _read_obj(store.state_path)
    if raw_state:
        store.state = ce.sanitize_state(raw_state, case)
    else:
        store.state = ce.new_state(case)
    store.state["nsfw"] = False
    seeded = False
    if not store.history:
        _append_narration(store, case)
        seeded = True
    store.loaded = True
    if seeded or not store.state_path.is_file() or not store.history_path.is_file():
        save_store(store)


def _tick(store: CaseStore, case: dict) -> None:
    """Time trigger only. Skipped while this account's turn is in flight."""
    if store.turn_lock.locked() or not store.state or store.state.get("ended"):
        return
    prev = store.state.get("act_id")
    was_ended = bool(store.state.get("ended"))
    ce.maybe_advance(case, store.state)
    if ce.current_act(case, store.state).get("is_final"):
        ce.force_end_unsolved(case, store.state)
    store.state["nsfw"] = False
    changed = False
    if store.state.get("act_id") != prev:
        _append_narration(store, case)
        changed = True
    if store.state.get("ended") and not was_ended:
        _append_ending(store)
        changed = True
    if changed:
        save_store(store)


def load_view(logs: Path, account: dict) -> dict:
    store = store_for(logs, account.get("id") or "")
    case = case_for(account)
    with store.data_lock:
        ensure(store, case)
        _tick(store, case)
        state = store.state or ce.new_state(case)
        display = state.get("display_image_id") or ce.act_image_id(case, state)
        return {
            "public": ce.public_state(case, state),
            "image_id": display,
            "history_turns": len(store.history),
        }


def history_public(logs: Path, account: dict) -> dict:
    store = store_for(logs, account.get("id") or "")
    case = case_for(account)
    with store.data_lock:
        ensure(store, case)
        messages = []
        for raw in store.history:
            text, _sidecar = strip_visible(raw.get("text") or "")
            item: dict = {"role": raw.get("role"), "text": text}
            if raw.get("kind"):
                item["kind"] = raw.get("kind")
            if raw.get("character_id"):
                item["character_id"] = raw.get("character_id")
                person = ce.character(case, raw.get("character_id"))
                if person and person.get("name"):
                    item["name"] = person.get("name")
            if raw.get("act_id"):
                item["act_id"] = raw.get("act_id")
            if raw.get("path"):
                item["path"] = raw.get("path")
            messages.append(item)
        return {
            "ok": True,
            "nsfw": False,
            "messages": messages,
            "history_turns": len(messages),
        }


def talk(logs: Path, account: dict, character_id: str) -> dict:
    store = store_for(logs, account.get("id") or "")
    case = case_for(account)
    with store.data_lock:
        ensure(store, case)
        try:
            ce.select_character(case, store.state, character_id)
        except ValueError as exc:
            return {"status": 400, "body": {"ok": False, "error": str(exc), "nsfw": False}}
        opening = None
        state = store.state or {}
        if not state.get("ended"):
            act_id = state.get("act_id")
            seen = any(
                message.get("kind") == "opening"
                and message.get("character_id") == character_id
                and message.get("act_id") == act_id
                for message in store.history
            )
            if not seen:
                person = ce.character(case, character_id) or {}
                opening = str(person.get("opening_line") or "")
                store.history.append(
                    {
                        "role": "assistant",
                        "kind": "opening",
                        "text": opening,
                        "character_id": character_id,
                        "act_id": act_id,
                    }
                )
        state["nsfw"] = False
        save_store(store)
        return {
            "status": 200,
            "body": {
                "ok": True,
                "nsfw": False,
                "opening": opening,
                "character_id": character_id,
                "state": ce.public_state(case, state),
                "image_id": ce.act_image_id(case, state),
            },
        }


def inspect(logs: Path, account: dict, spot_id: str) -> dict:
    store = store_for(logs, account.get("id") or "")
    case = case_for(account)
    with store.data_lock:
        ensure(store, case)
        state = store.state or {}
        res = ce.inspect_spot(case, state, spot_id)
        if not res.get("ok"):
            return {
                "status": 400,
                "body": {
                    "ok": False,
                    "nsfw": False,
                    "error": res.get("error") or "而家搜查唔到呢個位置。",
                    "state": ce.public_state(case, state),
                },
            }
        narration = str(res.get("narration") or "").strip()
        if narration and not res.get("already_inspected"):
            store.history.append(
                {
                    "role": "scene",
                    "kind": "inspection",
                    "text": narration,
                    "act_id": state.get("act_id"),
                }
            )
        state["nsfw"] = False
        save_store(store)
        return {
            "status": 200,
            "body": {
                "ok": True,
                "nsfw": False,
                "spot_id": res.get("spot_id"),
                "label": res.get("label"),
                "narration": narration,
                "discovered": res.get("discovered") or [],
                "already_inspected": bool(res.get("already_inspected")),
                "state": ce.public_state(case, state),
                "image_id": ce.act_image_id(case, state),
            },
        }


def _busy() -> dict:
    return {"status": 409, "body": {"ok": False, "error": "上一輪仲處理緊，請稍等。"}}


def accuse(logs: Path, account: dict, culprit_id: str, explanation: str) -> dict:
    store = store_for(logs, account.get("id") or "")
    if not store.turn_lock.acquire(blocking=False):
        return _busy()
    try:
        case = case_for(account)
        with store.data_lock:
            ensure(store, case)
            result = ce.accuse(case, store.state, culprit_id, explanation or "")
            state = store.state or {}
            if not result.get("ok"):
                return {
                    "status": 400,
                    "body": {
                        "ok": False,
                        "nsfw": False,
                        "error": result.get("error") or "而家未能提出推論。",
                        "state": ce.public_state(case, state),
                    },
                }
            name = ((state.get("accusation") or {}).get("culprit_name")) or culprit_id
            spoken = f"我認為係{name}。{(explanation or '').strip()}".strip()
            store.history.append(
                {
                    "role": "user",
                    "kind": "accusation",
                    "text": spoken,
                    "act_id": state.get("act_id"),
                }
            )
            _append_ending(store)
            state["nsfw"] = False
            save_store(store)
            return {
                "status": 200,
                "body": {
                    "ok": True,
                    "nsfw": False,
                    "cleared": bool(result.get("cleared")),
                    "ending": state.get("ending"),
                    "state": ce.public_state(case, state),
                    "image_id": ce.act_image_id(case, state),
                },
            }
    finally:
        store.turn_lock.release()


def recap(logs: Path, account: dict) -> dict:
    store = store_for(logs, account.get("id") or "")
    case = case_for(account)
    with store.data_lock:
        ensure(store, case)
        state = store.state or {}
        if not state.get("ended"):
            return {
                "status": 403,
                "body": {"ok": False, "error": "劇情回顧要等案件結束先睇到。"},
            }
        data = ce.recap(case, state)
        return {"status": 200, "body": {"ok": True, "nsfw": False, **data}}


def reset_account(logs: Path, account: dict) -> dict:
    store = store_for(logs, account.get("id") or "")
    if not store.turn_lock.acquire(blocking=False):
        return _busy()
    try:
        case = case_for(account)
        with store.data_lock:
            ensure(store, case)
            archive = store.root / "history-archive"
            archive.mkdir(parents=True, exist_ok=True)
            stamp = _stamp()
            if store.history:
                dest = archive / f"history-{stamp}.json"
                if dest.exists():
                    dest = archive / f"history-{stamp}-{uuid.uuid4().hex[:6]}.json"
                _atomic_write(
                    dest,
                    json.dumps(store.history, ensure_ascii=False, indent=2) + "\n",
                )
            if store.state:
                dest_state = archive / f"case-state-{stamp}.json"
                if dest_state.exists():
                    dest_state = archive / f"case-state-{stamp}-{uuid.uuid4().hex[:6]}.json"
                _atomic_write(
                    dest_state,
                    json.dumps(store.state, ensure_ascii=False, indent=2) + "\n",
                )
            store.history = []
            store.state = ce.new_state(case)
            store.state["nsfw"] = False
            _append_narration(store, case)
            save_store(store)
            return {
                "status": 200,
                "body": {
                    "ok": True,
                    "nsfw": False,
                    "mode": "case",
                    "history_turns": len(store.history),
                    "state": ce.public_state(case, store.state),
                    "image_id": ce.act_image_id(case, store.state),
                },
            }
    finally:
        store.turn_lock.release()


def apply_model_text(
    store: CaseStore,
    case: dict,
    user_turn: str,
    raw_text: str,
    *,
    path: str | None = None,
    speaker: str | None = None,
    use_speaker: bool = False,
    now: float | None = None,
) -> dict:
    """Strip fences, apply the model sidecar, then advance the act."""
    with store.data_lock:
        ensure(store, case)
        state = store.state or ce.new_state(case)
        user_visible, _ignored = strip_visible(user_turn)
        visible, sidecar = strip_visible(raw_text)
        visible, status_delta = ststatus.parse_status_sidecar(visible)
        if status_delta:
            state['ledger'] = ststatus.merge_ledger(state.get('ledger'), status_delta)
        if not visible:
            visible = "……對方冇再講落去。"
        prev_act = state.get("act_id")
        was_ended = bool(state.get("ended"))
        if not was_ended:
            ce.apply_sidecar(case, state, sidecar)
            ce.on_user_turn(case, state, now=now)
            if ce.current_act(case, state).get("is_final"):
                ce.force_end_unsolved(case, state)
        state["nsfw"] = False
        who = speaker if use_speaker else state.get("talking_to")
        store.history.append({"role": "user", "text": user_visible or user_turn, "act_id": prev_act})
        assistant = {
            "role": "assistant",
            "text": visible,
            "act_id": prev_act,
        }
        if who:
            assistant["character_id"] = who
        if path:
            assistant["path"] = path
        store.history.append(assistant)
        act_changed = state.get("act_id") != prev_act
        if act_changed:
            _append_narration(store, case)
        if state.get("ended") and not was_ended:
            _append_ending(store)
        save_store(store)
        return {
            "text": visible,
            "public": ce.public_state(case, state),
            "image_id": ce.act_image_id(case, state),
            "act_changed": act_changed,
            "ended": bool(state.get("ended")),
        }


def format_case_history(items: list[dict], case: dict) -> str:
    lines = []
    player = ((case.get("player") or {}).get("name")) or "柯南"
    for message in items:
        text, _sidecar = strip_visible(message.get("text") or "")
        if not text:
            continue
        if message.get("role") == "user":
            who = player
        elif message.get("role") == "scene":
            who = "旁白"
        else:
            person = ce.character(case, message.get("character_id"))
            who = (person or {}).get("name") or "對方"
        if len(text) > 1200:
            text = text[:1200] + "…"
        lines.append(f"{who}：\n{text}")
    return "\n\n".join(lines)
