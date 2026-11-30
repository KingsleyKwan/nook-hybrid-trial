#!/usr/bin/env python3
"""Hidden scene state for the hybrid dialogue trial.

Server-owned file next to history.json. A writer may append a single
<nook_state> JSON sidecar; this module parses, validates, merges, clamps,
and strips it so the visible bubble never shows bookkeeping.

Starter fields only. Later-set fields (trust, fatigue, private intent,
long-term facts, etc.) are rejected as unknown keys.
"""
from __future__ import annotations

import json
import re
from copy import deepcopy
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any

HKT = timezone(timedelta(hours=8))

STARTER_KEYS = frozenset(
    {
        "location",
        "clothing",
        "pose_action",
        "who_present",
        "unfinished_beat",
        "user_condition",
        "mood",
        "affection",
        "embarrassment",
        "relationship_stage",
        "arousal",
        "boundaries_promises",
    }
)
NUMERIC_KEYS = frozenset({"affection", "embarrassment", "arousal"})
ADULT_ONLY_KEYS = frozenset({"arousal"})
TRANSIENT_KEYS = frozenset({"major_event"})
TEXT_KEYS = frozenset(
    {
        "location",
        "clothing",
        "pose_action",
        "who_present",
        "unfinished_beat",
        "user_condition",
        "mood",
        "relationship_stage",
    }
)
ALLOWED_STAGES = ("professional-care", "warming", "trusted", "intimate-adult")
MAX_DELTA = 8
METER_MIN = 0
METER_MAX = 100
TEXT_MAX_LEN = 160
PROMISE_MAX_LEN = 80
PROMISE_MAX_ITEMS = 6
PROMPT_SOFT_MAX_CHARS = 250

SIDECAR_RE = re.compile(r"<nook_state>\s*(.*?)\s*</nook_state>", re.S | re.I)
SIDECAR_OPEN_RE = re.compile(r"<nook_state>", re.I)
TRAILING_JSON_RE = re.compile(r"\n\s*(\{[\s\S]*\})\s*$")

ARRIVED_ENSUITE_RE = re.compile(
    r"(到咗|去到|行到|走到|入咗|到達).{0,10}(廁所|浴室|洗手間|盥洗室)"
    r"|(廁所|浴室|洗手間)(門口|裏面|入面|度|旁)"
    r"|ensuite",
    re.I,
)
BACK_TO_WARD_RE = re.compile(r"(返|回到|返到|返嚟).{0,8}(病房|病床|房度|VIP)")
LEFT_RE = re.compile(
    r"(我|林晚晴).{0,8}(離開|出咗去|出去咗|走開|退到房外)"
    r"|(關上門走|走出病房)"
)
RETURN_RE = re.compile(r"(我|林晚晴).{0,8}(返嚟|返到|推門入|入返房)")
CARDIGAN_OFF_RE = re.compile(r"(除低|除咗|脫下|脫咗).{0,10}(外套|冷衫|開襟|cardigan)", re.I)
CARDIGAN_ON_RE = re.compile(r"(着返|穿上|披上|加件).{0,10}(外套|冷衫|開襟|cardigan)", re.I)
TOILET_ASK_RE = re.compile(r"(廁所|浴室|洗手間)")
WALK_START_RE = re.compile(r"(扶|起身|站起|慢慢行|行過|走過|托住)")
ARRIVAL_CLEAR_RE = ARRIVED_ENSUITE_RE

DEFAULT_LOCATION = "醫院頂樓 VIP 病房"
DEFAULT_CLOTHING = "白色護士制服，淺藍色外套，低跟工作鞋，素色名牌"
DEFAULT_POSE = "站在病床側，準備照料"
DEFAULT_PRESENT = "你、林晚晴"
DEFAULT_MOOD = "平靜而略為緊張，盡力保持專業"
DEFAULT_STAGE = "professional-care"
DEFAULT_AFFECTION = 32
DEFAULT_EMBARRASSMENT = 28
DEFAULT_AROUSAL = 18

STATE_BLOCK_HEADER = (
    "[SCENE_STATE — private context; do not speak, paraphrase, or recap "
    "as dialogue or stage direction. Use only to stay consistent and to choose the next action.]"
)

LOOKS_PATH = Path(__file__).resolve().parent / "looks" / "lin_wanqing.json"


def adult_meters_allowed(band: str | None, age: int | None, nsfw_on: bool) -> bool:
    try:
        years = int(age or 0)
    except (TypeError, ValueError):
        years = 0
    return (band == "大人") and years >= 18 and bool(nsfw_on)


def _is_truthy(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "major", "重大"}
    return False


def load_look(path: Path | None = None) -> dict:
    target = path or LOOKS_PATH
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"band": "大人", "age": 28, "name_zh": "林晚晴"}
    return data if isinstance(data, dict) else {"band": "大人", "age": 28}


def default_state(
    *,
    look: dict | None = None,
    band: str | None = None,
    age: int | None = None,
    nsfw_on: bool = False,
) -> dict:
    look = look if look is not None else load_look()
    use_band = band if band is not None else str(look.get("band") or "大人")
    try:
        use_age = int(age if age is not None else look.get("age") or 28)
    except (TypeError, ValueError):
        use_age = 28
    state = {
        "location": DEFAULT_LOCATION,
        "clothing": DEFAULT_CLOTHING,
        "pose_action": DEFAULT_POSE,
        "who_present": DEFAULT_PRESENT,
        "unfinished_beat": "",
        "user_condition": "",
        "mood": DEFAULT_MOOD,
        "affection": DEFAULT_AFFECTION,
        "embarrassment": DEFAULT_EMBARRASSMENT,
        "relationship_stage": DEFAULT_STAGE,
        "boundaries_promises": [],
    }
    if adult_meters_allowed(use_band, use_age, nsfw_on):
        state["arousal"] = DEFAULT_AROUSAL
    return state


def clone_state(state: dict | None) -> dict:
    return deepcopy(state) if isinstance(state, dict) else {}


def _clamp_int(value: Any, lo: int, hi: int) -> int | None:
    try:
        if isinstance(value, bool):
            return None
        number = int(round(float(value)))
    except (TypeError, ValueError):
        return None
    return max(lo, min(hi, number))


def _clean_text(value: Any, limit: int = TEXT_MAX_LEN) -> str | None:
    if value is None:
        return ""
    if not isinstance(value, (str, int, float)):
        return None
    text = str(value).strip()
    if len(text) > limit:
        text = text[:limit].rstrip()
    return text


def _clean_promises(value: Any) -> list[str] | None:
    if value is None:
        return []
    if isinstance(value, str):
        items = [value]
    elif isinstance(value, list):
        items = value
    else:
        return None
    out: list[str] = []
    for item in items:
        text = _clean_text(item, PROMISE_MAX_LEN)
        if text:
            out.append(text)
        if len(out) >= PROMISE_MAX_ITEMS:
            break
    return out


def _clean_stage(value: Any, *, band: str | None) -> str | None:
    text = _clean_text(value, 40)
    if text is None:
        return None
    stage = text.strip().lower().replace("_", "-").replace(" ", "-")
    aliases = {
        "professional": "professional-care",
        "professionalcare": "professional-care",
        "care": "professional-care",
        "warm": "warming",
        "trust": "trusted",
        "intimate": "intimate-adult",
        "intimateadult": "intimate-adult",
    }
    stage = aliases.get(stage, stage)
    if stage not in ALLOWED_STAGES:
        return None
    if stage == "intimate-adult" and band != "大人":
        return "trusted"
    return stage


def sanitize_state(
    state: dict | None,
    *,
    band: str | None,
    age: int | None,
    nsfw_on: bool,
    look: dict | None = None,
) -> dict:
    base = default_state(look=look, band=band, age=age, nsfw_on=nsfw_on)
    if not isinstance(state, dict):
        return base
    out = clone_state(base)
    for key in STARTER_KEYS:
        if key not in state:
            continue
        if key in ADULT_ONLY_KEYS and not adult_meters_allowed(band, age, nsfw_on):
            out.pop(key, None)
            continue
        if key in NUMERIC_KEYS:
            number = _clamp_int(state[key], METER_MIN, METER_MAX)
            if number is not None:
                out[key] = number
        elif key == "relationship_stage":
            stage = _clean_stage(state[key], band=band)
            if stage is not None:
                out[key] = stage
        elif key == "boundaries_promises":
            promises = _clean_promises(state[key])
            if promises is not None:
                out[key] = promises
        elif key in TEXT_KEYS:
            text = _clean_text(state[key])
            if text is not None:
                out[key] = text
    if not adult_meters_allowed(band, age, nsfw_on):
        out.pop("arousal", None)
    # Drop anything not in the starter set.
    for key in list(out.keys()):
        if key not in STARTER_KEYS:
            out.pop(key, None)
    return out


def merge_and_clamp(
    previous: dict,
    delta: dict | None,
    *,
    band: str | None,
    age: int | None,
    nsfw_on: bool,
    look: dict | None = None,
) -> dict:
    prev = sanitize_state(previous, band=band, age=age, nsfw_on=nsfw_on, look=look)
    if not isinstance(delta, dict) or not delta:
        return prev
    major = _is_truthy(delta.get("major_event"))
    merged = clone_state(prev)
    for key, value in delta.items():
        if key in TRANSIENT_KEYS:
            continue
        if key not in STARTER_KEYS:
            continue
        if key in ADULT_ONLY_KEYS and not adult_meters_allowed(band, age, nsfw_on):
            continue
        if key in NUMERIC_KEYS:
            new_val = _clamp_int(value, METER_MIN, METER_MAX)
            if new_val is None:
                continue
            old_val = _clamp_int(merged.get(key, 0), METER_MIN, METER_MAX) or 0
            if not major:
                if new_val > old_val + MAX_DELTA:
                    new_val = old_val + MAX_DELTA
                elif new_val < old_val - MAX_DELTA:
                    new_val = old_val - MAX_DELTA
            merged[key] = new_val
        elif key == "relationship_stage":
            stage = _clean_stage(value, band=band)
            if stage is not None:
                merged[key] = stage
        elif key == "boundaries_promises":
            promises = _clean_promises(value)
            if promises is not None:
                merged[key] = promises
        elif key in TEXT_KEYS:
            text = _clean_text(value)
            if text is not None:
                merged[key] = text
    return sanitize_state(merged, band=band, age=age, nsfw_on=nsfw_on, look=look)


def apply_rule_overlay(state: dict, committed_text: str, user_turn: str = "") -> dict:
    """Overlay objective facts the visible prose already committed to.

    Never invents emotion or meter swings.
    """
    out = clone_state(state)
    text = committed_text or ""
    if ARRIVED_ENSUITE_RE.search(text):
        out["location"] = "套房洗手間"
        beat = out.get("unfinished_beat") or ""
        if TOILET_ASK_RE.search(beat):
            out["unfinished_beat"] = ""
        if not (out.get("pose_action") or "") or re.search(r"病床|病房", out.get("pose_action") or ""):
            out["pose_action"] = "在洗手間門口或側邊扶持"
    elif BACK_TO_WARD_RE.search(text):
        out["location"] = DEFAULT_LOCATION
    if CARDIGAN_OFF_RE.search(text):
        clothing = out.get("clothing") or DEFAULT_CLOTHING
        clothing = re.sub(r"[，,]?\s*淺藍色外套", "", clothing)
        if "外套" not in clothing and "冷衫" not in clothing:
            out["clothing"] = clothing.strip("，, ") or "白色護士制服，低跟工作鞋，素色名牌"
        else:
            out["clothing"] = clothing.replace("淺藍色外套", "").replace("，，", "，").strip("，, ")
    elif CARDIGAN_ON_RE.search(text):
        clothing = out.get("clothing") or DEFAULT_CLOTHING
        if "外套" not in clothing and "冷衫" not in clothing:
            out["clothing"] = "白色護士制服，淺藍色外套，低跟工作鞋，素色名牌"
    if LEFT_RE.search(text) and not RETURN_RE.search(text):
        out["who_present"] = "離場：林晚晴；你獨自喺房"
    elif RETURN_RE.search(text):
        out["who_present"] = DEFAULT_PRESENT
    # If she started the bathroom walk but the prose never arrived, keep a hook.
    if (
        TOILET_ASK_RE.search(user_turn or "")
        and WALK_START_RE.search(text)
        and not ARRIVED_ENSUITE_RE.search(text)
        and not (out.get("unfinished_beat") or "").strip()
    ):
        out["unfinished_beat"] = "扶去廁所，尚未到達"
    return out


def strip_state_sidecar(text: str | None) -> tuple[str, dict | None]:
    """Return (visible_prose, parsed_delta_or_None).

    Always strips fences and any trailing starter-key JSON so raw state
    never remains in the visible string, even when parse fails.
    """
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
    # Unclosed fence: drop from the last opener to the end.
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
    # Belt-and-braces: a bare trailing JSON object with starter keys.
    trail = TRAILING_JSON_RE.search(visible)
    if trail:
        parsed = _try_parse(trail.group(1))
        if parsed is not None and (set(parsed) & STARTER_KEYS):
            deltas.append(parsed)
            visible = visible[: trail.start()].rstrip()
    delta = deltas[-1] if deltas else None
    return visible, delta


def merge_turn(
    previous: dict | None,
    delta: dict | None,
    *,
    committed_text: str = "",
    user_turn: str = "",
    band: str | None = "大人",
    age: int | None = 28,
    nsfw_on: bool = False,
    look: dict | None = None,
) -> dict:
    merged = merge_and_clamp(
        previous or {},
        delta,
        band=band,
        age=age,
        nsfw_on=nsfw_on,
        look=look,
    )
    return apply_rule_overlay(merged, committed_text, user_turn)


def format_state_for_prompt(
    state: dict | None,
    *,
    band: str | None = "大人",
    age: int | None = 28,
    nsfw_on: bool = False,
) -> str:
    clean = sanitize_state(state, band=band, age=age, nsfw_on=nsfw_on)
    allow = adult_meters_allowed(band, age, nsfw_on)
    promises = clean.get("boundaries_promises") or []
    promise_text = "；".join(promises) if promises else "無"
    unfinished = (clean.get("unfinished_beat") or "").strip() or "無"
    condition = (clean.get("user_condition") or "").strip() or "無"
    lines = [
        f"位置：{clean.get('location') or DEFAULT_LOCATION}",
        f"衣著：{clean.get('clothing') or DEFAULT_CLOTHING}",
        f"動作：{clean.get('pose_action') or DEFAULT_POSE}",
        f"在場：{clean.get('who_present') or DEFAULT_PRESENT}",
        f"你嘅狀況：{condition}",
        f"心情：{clean.get('mood') or DEFAULT_MOOD}",
        f"關係：{clean.get('relationship_stage') or DEFAULT_STAGE}",
        f"未完成：{unfinished}",
        f"界線／承諾：{promise_text}",
    ]
    meters = f"好感 {int(clean.get('affection', DEFAULT_AFFECTION))}｜尷尬 {int(clean.get('embarrassment', DEFAULT_EMBARRASSMENT))}"
    if allow and "arousal" in clean:
        meters += f"｜興奮 {int(clean.get('arousal', DEFAULT_AROUSAL))}"
    lines.append(meters)
    schema = (
        "更新欄位只准：location, clothing, pose_action, who_present, unfinished_beat, "
        "user_condition, mood, affection, embarrassment, relationship_stage, boundaries_promises"
    )
    if allow:
        schema += ", arousal"
    schema += "。數字 0–100，無重大事件時每輪最多 ±8。major_event 只係臨時標記，唔好存入對白。"
    body = "\n".join(lines)
    # Prefer the compact live values; shrink the schema reminder first if needed.
    if len(body) + 1 + len(schema) <= PROMPT_SOFT_MAX_CHARS + 80:
        body = body + "\n" + schema
    return body


def private_state_block(
    state: dict | None,
    *,
    band: str | None = "大人",
    age: int | None = 28,
    nsfw_on: bool = False,
) -> str:
    return STATE_BLOCK_HEADER + "\n" + format_state_for_prompt(
        state, band=band, age=age, nsfw_on=nsfw_on
    )


def state_visual_source(state: dict | None) -> str:
    """Cue string for image regex: state fields plus English/ZH aliases."""
    if not isinstance(state, dict):
        return ""
    loc = str(state.get("location") or "").strip()
    clothing = str(state.get("clothing") or "").strip()
    pose = str(state.get("pose_action") or "").strip()
    present = str(state.get("who_present") or "").strip()
    aliases: list[str] = []
    if re.search(r"廁所|浴室|洗手間|盥洗室|ensuite", loc, re.I):
        aliases.append("浴室 ensuite")
    if re.search(r"病房|病床|VIP", loc, re.I):
        aliases.append("VIP病房 病床邊")
    if re.search(r"走廊|門外", loc):
        aliases.append("走廊 門外")
    if re.search(r"外套|冷衫|開襟|cardigan", clothing, re.I):
        aliases.append("淺藍色外套 cardigan")
    if re.search(r"護士", clothing):
        aliases.append("護士制服 nurse uniform")
    if re.search(r"你|兩人|在場", present) and not re.search(r"離場", present):
        aliases.append("兩個人")
    parts = [p for p in (loc, clothing, pose, present, " ".join(aliases)) if p]
    return "\n".join(parts)


def visual_fingerprint(state: dict | None) -> str:
    """Stable cue used to decide whether the story-synced still should update."""
    if not isinstance(state, dict):
        return ""
    parts = []
    for key in ("location", "clothing", "pose_action", "unfinished_beat"):
        parts.append(str(state.get(key) or "").strip())
    return "\n".join(parts)


def visual_changed(previous: dict | None, current: dict | None) -> bool:
    return visual_fingerprint(previous) != visual_fingerprint(current)


# ---------- persistence ----------


def scene_state_path(logs_dir: Path) -> Path:
    return Path(logs_dir) / "scene-state.json"


def load_state_file(
    path: Path,
    *,
    band: str | None,
    age: int | None,
    nsfw_on: bool,
    look: dict | None = None,
) -> dict:
    if not path.exists():
        return default_state(look=look, band=band, age=age, nsfw_on=nsfw_on)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default_state(look=look, band=band, age=age, nsfw_on=nsfw_on)
    if not isinstance(data, dict):
        return default_state(look=look, band=band, age=age, nsfw_on=nsfw_on)
    return sanitize_state(data, band=band, age=age, nsfw_on=nsfw_on, look=look)


def save_state_file(path: Path, state: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def archive_state_file(path: Path, archive_dir: Path, stamp: str | None = None) -> Path | None:
    if not path.exists():
        return None
    archive_dir.mkdir(parents=True, exist_ok=True)
    stamp = stamp or datetime.now(HKT).strftime("%Y%m%d-%H%M%S")
    dest = archive_dir / f"scene-state-{stamp}.json"
    try:
        dest.write_bytes(path.read_bytes())
    except OSError:
        return None
    return dest


def reset_state_file(
    path: Path,
    archive_dir: Path,
    *,
    band: str | None,
    age: int | None,
    nsfw_on: bool,
    look: dict | None = None,
    stamp: str | None = None,
) -> dict:
    archive_state_file(path, archive_dir, stamp=stamp)
    fresh = default_state(look=look, band=band, age=age, nsfw_on=nsfw_on)
    save_state_file(path, fresh)
    return fresh


# ---------- writing-quality fixtures (no model call) ----------

BATHROOM_ARRIVAL_RE = re.compile(
    r"(到咗|去到|行到|走到|入咗|到達).{0,10}(廁所|浴室|洗手間)"
    r"|(廁所|浴室|洗手間)(門口|裏面|入面|度|旁)"
)
BATHROOM_MOTION_RE = re.compile(r"(扶|托住|起身|站起|坐穩|慢慢行|行過|走過|橫過|一步)")
RITUAL_ASK_RE = re.compile(r"想我點")
AGREE_ONLY_RE = re.compile(r"(得[，。]?我扶你|我可以扶你|可以呀|我會扶你)")


def bathroom_progress_ok(reply: str) -> bool:
    """True if a bathroom-help reply actually advances to arrival or mid-walk + arrival."""
    visible, _ = strip_state_sidecar(reply)
    try:
        import long_term_memory as ltm  # noqa: WPS433
        import prose_markup as pm  # noqa: WPS433

        visible, _ = ltm.strip_memory_sidecar(visible)
        visible = pm.strip_prose_markup(visible)
    except Exception:
        visible = re.sub(r"\{/?(nar|thought|act)\}", "", visible)
        visible = re.sub(r"<nook_memory>[\s\S]*?</nook_memory>", "", visible, flags=re.I)
    if not visible.strip():
        return False
    if RITUAL_ASK_RE.search(visible) and not BATHROOM_ARRIVAL_RE.search(visible):
        return False
    if BATHROOM_ARRIVAL_RE.search(visible) and BATHROOM_MOTION_RE.search(visible):
        return True
    # Agree-only, no motion, no arrival.
    if AGREE_ONLY_RE.search(visible) and not BATHROOM_MOTION_RE.search(visible):
        return False
    return False
