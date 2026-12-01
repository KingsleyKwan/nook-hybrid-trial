#!/usr/bin/env python3
"""In-chat stills for the Nook hybrid trial (identity-first).

Each still is a short visual beat card, not a dump of recent chat,
scenario prose, or personality. Frozen identity stays separate from
style and scene. 呢個場面 keeps the chosen face via a light IP-Adapter on the portrait
and lets the prompt set a wider environmental crop. Candidate 換圖 stills may use text-to-image.

Does not print secrets. Live Nook is not touched.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

import identity as ident

ROOT = Path(__file__).resolve().parent
TRIAL_ROOT = ROOT.parent
LOGS = ROOT / "logs"
SCENE_DIR = LOGS / "scene-images"
SETTINGS_FILE = LOGS / "story-settings.json"
BACKEND_URL = os.environ.get("NOOK_IMAGE_BACKEND", "http://127.0.0.1:9933").rstrip("/")

# Default adult-story setting for this VIP-ward seed. Kids/teen bands
# must force these off (this trial currently ships one 大人 seed).
DEFAULT_SETTINGS = {
    "nsfw": True,
    "auto_image": True,
    "cover": False,
    "style": "柔光細緻動漫",
    "character_id": "lin_wanqing",
}

STYLE_CHIPS = {
    "柔光細緻動漫": {
        "label": "柔光細緻動漫",
        "positive": [
            "soft luminous anime illustration",
            "fine hair strands",
            "detailed fabric and lighting",
            "bright lively eyes with gentle bloom",
            "delicate skin shading",
            "warm emotional mood",
            "painted background slightly soft-focus",
            "semi-realistic anime illustration",
        ],
        # Illustration, not a cinematic photograph.
        "strip": [
            "photorealistic",
            "photograph",
            "photo",
            "cinematic still photo",
            "cinematic photograph",
            "DSLR",
            "live action",
            "realistic skin pores",
            "shot on film",
        ],
    },
    "真實系": {
        "label": "真實系",
        "positive": [
            "realistic illustration",
            "natural lighting",
            "detailed realistic skin",
            "painted realistic style",
        ],
        "strip": [
            "anime",
            "niji",
            "cel shading",
            "cel-shading",
            "manga",
            "chibi",
            "soft luminous anime illustration",
            "semi-realistic anime illustration",
            "anime illustration",
        ],
    },
}

DEFAULT_STYLE = "柔光細緻動漫"

# Quality tags for Animagine XL 3.1 (model-specific, not identity).
QUALITY_POS = [
    "masterpiece",
    "best quality",
    "very aesthetic",
    "absurdres",
]
QUALITY_NEG = [
    "lowres",
    "worst quality",
    "bad quality",
    "artistic error",
    "bad anatomy",
    "bad hands",
    "extra digits",
    "fewer digits",
    "watermark",
    "logo",
    "signature",
    "text",
    "letters",
    "title",
    "subtitle",
    "speech bubble",
    "typography",
    "chinese text",
    "korean text",
    "english text",
    "signage",
    "readable sign",
    "nametag with text",
    "written words",
    "caption",
]

ALWAYS_NEG_AGE = [
    "child",
    "loli",
    "shota",
    "teen",
    "teenager",
    "underage",
    "young girl",
    "kid",
    "toddler",
    "little girl",
    "schoolgirl",
    "sailor uniform",
    "school uniform",
    "seifuku",
    "sailor collar",
]

SFW_NEG = [
    "nsfw",
    "nude",
    "nudity",
    "explicit",
    "sexual",
    "genitalia",
    "nipples",
]

COVER_POS = [
    "tasteful composition",
    "clothed",
    "covered chest",
    "covered groin",
    "modest framing",
    "fabric covering",
    "no nudity",
]

# Portrait vs scene crops.
PORTRAIT_BEAT = {
    "camera": "head-and-shoulders portrait, 3:4 crop, face large in frame, looking toward the viewer, one person, simple background",
    "pose": "standing still, facing the viewer, shoulders square, calm expression",
    "scene": "plain soft background, no signage, no readable text",
    "light": "soft even portrait lighting, gentle bloom on the eyes",
}

SHEET_BEAT = {
    "camera": "character design reference sheet, two views of the same adult woman side by side, front view and three-quarter view, same face, same hair, same outfit, empty background, no labels, no text, no typography",
    "pose": "neutral standing pose, arms relaxed, facing forward in the left view and turned three-quarter in the right view",
    "scene": "plain light background, no furniture, no signage",
    "light": "even studio-like illustration lighting",
}

SCENE_CAMERA_DEFAULT = "medium-wide shot, from the knees up, room visible around the character, not a close-up"
SCENE_CAMERA_TWO = "medium-wide shot, two adults in the room, not a close-up"
PUPPET_CAMERA = (
    "mid-shot to mid-full, from the thighs or knees up, pose and clothing readable, "
    "enough of the room visible, not a tight face close-up, not a head-and-shoulders portrait"
)
PUPPET_CAMERA_TWO = (
    "mid-shot to mid-full, two adults, from the thighs or knees up, pose and clothing readable, "
    "enough of the room visible, not a tight face close-up, not a head-and-shoulders portrait"
)
SCENE_LIKE_MODES = frozenset({"scene", "puppet"})
SCENE_NEG = [
    "close-up",
    "extreme close-up",
    "face close-up",
    "headshot",
    "head-and-shoulders portrait",
    "face filling the frame",
    "portrait crop",
    "cropped face",
    "simple background",
    "empty background",
    "plain background",
    "white background",
    "studio background",
    "character sheet",
    "two views",
    "multiple views",
    "reference sheet",
]
SCENE_IP_ADAPTER_SCALE = 0.40

# Visual keyword map (HK Cantonese / ZH-Hant / a little English).
# Only fills beat-card slots. Never pasted into the prompt as raw chat.
# Optional 4th item is pose priority: 0 action/contact, 1 posture, 2 expression/prop.
# Pose values may be a str or {"nsfw": "...", "sfw": "..."}.
BEAT_CUES = [
    (r"裙入面|探入裙|放去.{0,12}裙|手放.{0,12}裙|掀.{0,8}裙|裙擺被|裙料被|入裙", "pose", {
        "nsfw": "adult man close beside her, his hand at her waist under the skirt hem, she leans slightly closer and does not pull away, both faces visible",
        "sfw": "adult man close beside her, his hand at her waist, skirt in place, she leans slightly closer, both faces visible",
    }, 0),
    (r"放.{0,8}腰|手.{0,8}腰|腰側|攬住腰|條腰|貼實", "pose", {
        "nsfw": "adult man close beside her, his hand on her waist, she leans slightly closer, both faces visible",
        "sfw": "adult man close beside her, his hand on her waist, she leans slightly closer, both faces visible",
    }, 0),
    (r"攬|擁抱|拥抱|hug|embrace", "pose", "leaning into a gentle adult embrace, both faces visible", 0),
    (r"吻|親吻|亲吻|kiss", "pose", "leaning in close, intimate adult almost-kiss, both faces visible", 0),
    (r"挨近|靠近|贴近|靠過嚟", "pose", "two adults leaning in close, both faces visible", 0),
    (r"瞓|入睡|睡着|疲倦|好瞓|sleepy|drowsy", "pose", "sitting drowsily on the bed, heavy eyelids, quiet night", 1),
    (r"病床邊|床邊|坐喺床|坐在床|坐低|坐下|坐喺", "pose", "sitting on the edge of a hospital bed", 1),
    (r"窗邊|窗前|靠窗|望窗|窗外|window", "pose", "standing by a large night window, looking out, then glancing back", 1),
    (r"茶|熱茶|茶杯|水杯|teacup", "pose", "holding a warm teacup in both hands", 2),
    (r"笑|微笑|淺笑|微笑着", "pose", "gentle smile, soft expression", 2),
    (r"夜燈|檯燈|床頭燈|暖光|燈亮", "light", "warm bedside lamp light, soft bloom"),
    (r"月光|窗光|城市燈", "light", "cool city-light and moonlight from the window, warm lamp fill"),
    (r"走廊|門外", "scene", "quiet hospital corridor just outside the VIP room, no signage"),
    (r"浴室|沖涼|廁所|洗手間|盥洗室|ensuite", "scene", "softly lit ensuite, steam, no signage"),
    (r"窗邊|窗前|靠窗|望窗|窗外|window", "scene_add", "large night window and city lights in the background"),
    (r"睡衣|睡裙", "outfit", "soft modest nightwear, no text on fabric"),
    (r"便服|私服|換咗衫|換了衣服", "outfit", "simple off-duty knit top and trousers, no logos"),
    (r"外套|大衣", "outfit", "pale coat over the current outfit, no logos"),
    (r"護士服|護士制服|nurse uniform", "outfit", "white nurse uniform, no logos"),
    (r"冷衫|開襟|cardigan|毛衣", "outfit", "pale blue cardigan over the current outfit"),
    (r"裙|裙擺|裙料", "outfit", "skirt visible"),
]

TWO_PERSON_RE = re.compile(
    r"我哋|兩個人|兩人|擁抱|揽|hug|kiss|吻|你隻手|我隻手|掌心|條腰|挨近|攬住|我放|放去|貼實|唔撥開|冇撥開|beside|his hand|her waist"
)
KEEP_OUTFIT = "same clothes as the identity reference, do not change the outfit"
WINDOW_BACKDROP = "large night window and city lights in the background"

CJK_RE = re.compile(r"[\u3400-\u9fff\u3040-\u30ff\uac00-\ud7af]")
ILLEGAL_HINT = re.compile(
    r"(未成年|小女孩|小男孩|幼女|蘿莉|正太|兒童|小孩|underage|child\s*porn|loli|shota)",
    re.I,
)

JOBS: dict[str, dict] = {}
jobs_lock = threading.Lock()
image_lock = threading.Lock()
last_session_activity = 0.0
_settings_lock = threading.Lock()


def touch_session() -> None:
    global last_session_activity
    last_session_activity = time.time()


def image_busy() -> bool:
    if image_lock.locked():
        return True
    with jobs_lock:
        return any(j.get("status") in {"queued", "running"} for j in JOBS.values())


def load_settings() -> dict:
    data = dict(DEFAULT_SETTINGS)
    if SETTINGS_FILE.exists():
        try:
            raw = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                data.update({k: raw[k] for k in DEFAULT_SETTINGS if k in raw})
        except (OSError, json.JSONDecodeError):
            pass
    # Single adult seed in this trial; still refuse to turn NSFW on for non-大人.
    look = ident.load_look(data.get("character_id") or "lin_wanqing")
    if look.get("band") != "大人" or int(look.get("age") or 0) < 18:
        data["nsfw"] = False
    if data.get("style") not in STYLE_CHIPS:
        data["style"] = DEFAULT_STYLE
    return data


def save_settings(update: dict) -> dict:
    with _settings_lock:
        data = load_settings()
        if "nsfw" in update:
            data["nsfw"] = bool(update["nsfw"])
        if "auto_image" in update:
            data["auto_image"] = bool(update["auto_image"])
        if "cover" in update:
            data["cover"] = bool(update["cover"])
        if "style" in update and update["style"] in STYLE_CHIPS:
            data["style"] = update["style"]
        look = ident.load_look(data.get("character_id") or "lin_wanqing")
        if look.get("band") != "大人" or int(look.get("age") or 0) < 18:
            data["nsfw"] = False
        SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = SETTINGS_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        tmp.replace(SETTINGS_FILE)
        return data


def public_settings() -> dict:
    data = load_settings()
    return {"ok": True, **data, "styles": [STYLE_CHIPS[k]["label"] for k in STYLE_CHIPS]}


def backend_status() -> dict:
    """Probe the local image backend. Must fail gracefully if missing."""
    url = BACKEND_URL + "/health"
    try:
        req = urllib.request.Request(url, method="GET")
        with urllib.request.urlopen(req, timeout=0.8) as res:
            raw = res.read().decode("utf-8", errors="replace")
        data = json.loads(raw) if raw else {}
        ready = bool(data.get("ok") and data.get("ready"))
        return {
            "ok": True,
            "reachable": True,
            "ready": ready,
            "loading": bool(data.get("loading")),
            "modes": data.get("modes") or [],
            "model": data.get("model"),
            "detail": data.get("detail") or ("ready" if ready else "loading"),
        }
    except Exception as exc:
        return {
            "ok": True,
            "reachable": False,
            "ready": False,
            "loading": False,
            "modes": [],
            "model": None,
            "detail": "unavailable",
            "error": type(exc).__name__,
        }


def unavailable_message(status: dict | None = None) -> str:
    status = status or backend_status()
    if status.get("ready"):
        return ""
    if status.get("reachable") and (status.get("loading") or not status.get("ready")):
        return "生圖模型載入中，請稍候再試。"
    return (
        "生圖後端尚未安裝。等 A40 開咗之後，"
        "喺 volume 跑 image-gen/install.sh 就可以用。"
    )


def identity_lock_tags(look: dict) -> list[str]:
    lock = look.get("identity_lock") or {}
    tags: list[str] = []
    if lock.get("solo_default"):
        tags.append(lock["solo_default"])
    for key in ("age_tags", "face", "eyes", "hair", "accessories", "skin", "body", "expression_default"):
        tags.extend(lock.get(key) or [])
    # Belt-and-braces adult lock, even if a look file is edited poorly.
    if "adult woman" not in tags and "adult man" not in tags:
        tags.extend(["adult", "18+ years old", "mature face"])
    return _unique(tags)


def style_tags(style_name: str) -> tuple[list[str], list[str]]:
    chip = STYLE_CHIPS.get(style_name) or STYLE_CHIPS[DEFAULT_STYLE]
    return list(chip["positive"]), list(chip["strip"])


def _unique(tags: list[str]) -> list[str]:
    seen = set()
    out = []
    for t in tags:
        t = (t or "").strip()
        if not t:
            continue
        key = t.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(t)
    return out


def _strip_opposing(tags: list[str], opposing: list[str]) -> list[str]:
    drop = {s.lower() for s in opposing if s}
    kept = []
    for t in tags:
        tl = t.lower()
        if tl in drop:
            continue
        if any(re.search(r"(?<![a-z0-9])" + re.escape(s) + r"(?![a-z0-9])", tl) for s in drop):
            continue
        kept.append(t)
    return kept


def _flatten_tags(parts: list[str]) -> list[str]:
    out = []
    for part in parts:
        for bit in str(part or "").split(","):
            bit = bit.strip()
            if bit:
                out.append(bit)
    return out


def contains_cjk(text: str) -> bool:
    return bool(CJK_RE.search(text or ""))


def sanitize_visual(text: str) -> str:
    """Drop CJK and prose so the SD prompt cannot paint letters."""
    if not text:
        return ""
    text = CJK_RE.sub(" ", text)
    text = re.sub(r"【[^】]*】", " ", text)
    text = re.sub(r"\s+", " ", text).strip(" ,;.")
    # Reject leftover long prose (chat dumps).
    if len(text) > 280:
        text = text[:280].rsplit(" ", 1)[0]
    return text



def _resolve_cue_value(value, *, nsfw: bool) -> str:
    if isinstance(value, dict):
        key = "nsfw" if nsfw else "sfw"
        return (value.get(key) or value.get("sfw") or value.get("nsfw") or "").strip()
    return (value or "").strip()


def _compose_pose(source: str, *, nsfw: bool) -> str | None:
    """Join a specific action with a posture. Expression-only cues fill gaps."""
    by_tier: dict[int, list[str]] = {0: [], 1: [], 2: []}
    for cue in BEAT_CUES:
        rx, slot, value = cue[0], cue[1], cue[2]
        tier = cue[3] if len(cue) > 3 else 1
        if slot != "pose" or not re.search(rx, source):
            continue
        resolved = _resolve_cue_value(value, nsfw=nsfw)
        if resolved and resolved not in by_tier[tier]:
            by_tier[tier].append(resolved)
    parts = []
    if by_tier[0]:
        parts.append(by_tier[0][0])
    if by_tier[1]:
        # Keep a location/posture (sit, window) if the action did not already include it.
        for item in by_tier[1]:
            if parts and ("window" in item and "window" in parts[0]):
                continue
            if parts and ("bed" in item and "bed" in parts[0]):
                continue
            parts.append(item)
            break
    if not parts and by_tier[2]:
        parts.extend(by_tier[2][:1])
    elif parts and by_tier[2]:
        extra = by_tier[2][0]
        if extra not in parts[0]:
            parts.append(extra)
    if not parts:
        return None
    # Keep the joined pose short so it still fits in CLIP's first window.
    joined = ", ".join(parts)
    words = joined.split()
    if len(words) > 42:
        joined = " ".join(words[:42])
    return joined


def extract_beat(
    *,
    mode: str,
    hint: str = "",
    recent_visual_text: str = "",
    last: dict | None = None,
    look: dict,
    style: str,
    nsfw: bool,
    cover: bool,
    scene_state: dict | None = None,
) -> dict:
    """Build a short visual beat card. Does not copy chat lines into the card."""
    hint = (hint or "").strip()
    state_src = ""
    try:
        import scene_state as ss  # noqa: WPS433

        state_src = ss.state_visual_source(scene_state)
    except Exception:
        state_src = ""
    # Prefer hidden state (location / clothing / pose / presence). Regex on
    # recent chat is only a fallback, and never a transcript dump into the prompt.
    if state_src.strip():
        if scene_state and (scene_state.get("pose_action") or "").strip():
            source = f"{hint}\n{state_src}"
        else:
            source = f"{hint}\n{state_src}\n{recent_visual_text or ''}"
    else:
        source = f"{hint}\n{recent_visual_text or ''}"
    scene_like = mode in SCENE_LIKE_MODES
    use_nsfw_pose = bool(nsfw) and not cover and scene_like
    pose = _compose_pose(source, nsfw=use_nsfw_pose)
    light = None
    scene = None
    outfit = None
    camera = None
    scene_adds = []
    outfits = []
    for cue in BEAT_CUES:
        rx, slot, value = cue[0], cue[1], cue[2]
        if not re.search(rx, source):
            continue
        if slot == "pose":
            continue
        resolved = _resolve_cue_value(value, nsfw=use_nsfw_pose)
        if slot == "light" and not light:
            light = resolved
        elif slot == "scene" and not scene:
            scene = resolved
        elif slot == "scene_add" and resolved:
            scene_adds.append(resolved)
        elif slot == "outfit" and resolved:
            outfits.append(resolved)
        elif slot == "camera" and not camera:
            camera = resolved

    english_hint = sanitize_visual(hint)
    # English-only hint may add a short pose/scene clause; never the raw hint if it had CJK.
    if english_hint and not pose and len(english_hint.split()) <= 24:
        pose = english_hint
    if outfits:
        outfit = ", ".join(_unique([KEEP_OUTFIT] + outfits))

    if mode == "portrait":
        base = dict(PORTRAIT_BEAT)
        people = "1girl, solo"
    elif mode == "sheet":
        base = dict(SHEET_BEAT)
        people = "1girl, two views of the same person, character sheet"
    else:
        default_camera = PUPPET_CAMERA if mode == "puppet" else SCENE_CAMERA_DEFAULT
        base = {
            "camera": camera or default_camera,
            "pose": pose or "standing naturally in the room, relaxed adult posture",
            "scene": scene or ", ".join(look.get("default_setting_en") or []),
            "light": light or "warm bedside lamp, soft illustration bloom, not a photograph",
        }
        people = "1girl, solo"
        # Two-person frame when the current beat has both adults acting.
        if TWO_PERSON_RE.search(source) or (pose and "adult man" in pose):
            people = "1girl, 1man, two adults, same woman as the identity lock"
            if not camera:
                base["camera"] = PUPPET_CAMERA_TWO if mode == "puppet" else SCENE_CAMERA_TWO
        if scene_adds:
            extra = ", ".join(_unique(scene_adds))
            if extra and extra not in (base.get("scene") or ""):
                base["scene"] = (base.get("scene") + ", " if base.get("scene") else "") + extra

    if pose:
        base["pose"] = pose
    if light:
        base["light"] = light
    if scene:
        base["scene"] = scene
    if camera:
        base["camera"] = camera
    default_outfit = ", ".join(look.get("default_outfit_en") or [])
    if scene_like:
        base["outfit"] = outfit or ", ".join([KEEP_OUTFIT] + ([default_outfit] if default_outfit else []))
    else:
        base["outfit"] = outfit or default_outfit
    base["people"] = people
    base["style"] = style if style in STYLE_CHIPS else DEFAULT_STYLE
    base["nsfw"] = bool(nsfw) and not cover and scene_like
    base["cover"] = bool(cover) or not nsfw or not scene_like
    base["mode"] = mode
    base["delta"] = _delta_vs(last, base)
    return base


def _delta_vs(last: dict | None, current: dict) -> str:
    if not last:
        return "first still of this look"
    changes = []
    for key in ("pose", "outfit", "scene", "light", "camera"):
        a = (last.get(key) or "").strip().lower()
        b = (current.get(key) or "").strip().lower()
        if a and b and a != b:
            changes.append(f"{key} changed")
    if not changes:
        return "same identity, slight shift in the same scene"
    return "same identity; " + ", ".join(changes)


def beat_to_prompts(look: dict, beat: dict) -> tuple[str, str, list[str]]:
    """Assemble a short SD prompt from the beat card. No chat dump."""
    style_name = beat.get("style") or DEFAULT_STYLE
    style_pos, style_strip = style_tags(style_name)
    ident_tags = identity_lock_tags(look)

    # Style chips must not overwrite locked traits (eye color, hair, glasses, …).
    locked = [t.lower() for t in (look.get("identity_lock") or {}).get("locked_traits") or []]
    ident_tags = _strip_opposing(ident_tags, style_strip)
    # Re-assert locked traits after any strip.
    for trait in (look.get("identity_lock") or {}).get("locked_traits") or []:
        if trait.lower() not in {t.lower() for t in ident_tags}:
            ident_tags.append(trait)

    parts = []
    parts.extend(QUALITY_POS)
    parts.extend(style_pos)
    # Scene stills: put camera / room / pose first so CLIP's 77-token window
    # actually sees the environment. Identity is carried by IP-Adapter plus a
    # short lock at the end. Portrait / sheet keep identity first.
    if beat.get("mode") in SCENE_LIKE_MODES:
        # Keep style short so the room and pose fit in CLIP's first 77 tokens.
        parts = list(QUALITY_POS) + list(style_pos[:2])
        parts.append(beat.get("camera") or SCENE_CAMERA_DEFAULT)
        parts.append(beat.get("pose") or "")
        parts.append(beat.get("outfit") or "")
        parts.append(beat.get("scene") or "")
        parts.append(beat.get("light") or "")
        parts.append(beat.get("people") or "1girl, solo")
        compact = list((look.get("identity_lock") or {}).get("locked_traits") or [])
        for trait in ident_tags:
            if trait.lower() not in {t.lower() for t in compact}:
                compact.append(trait)
        parts.extend(compact[:12])
    else:
        parts.extend(ident_tags)
        parts.append(beat.get("people") or "1girl, solo")
        parts.append(beat.get("outfit") or "")
        parts.append(beat.get("pose") or "")
        parts.append(beat.get("camera") or "")
        parts.append(beat.get("scene") or "")
        parts.append(beat.get("light") or "")
    if beat.get("delta") and beat["delta"] != "first still of this look":
        parts.append(beat["delta"])
    if beat.get("cover"):
        parts.extend(COVER_POS)

    positive_tags = _unique([sanitize_visual(p) for p in _flatten_tags(parts) if p])
    # Drop any style tag that would fight the locked identity wording.
    # (We never let style remove locked eye color, hair, or glasses; already re-asserted.)
    positive_tags = _strip_opposing(positive_tags, style_strip)

    negatives = list(QUALITY_NEG) + list(ALWAYS_NEG_AGE)
    negatives.extend(look.get("forbidden_looks") or [])
    negatives.extend(style_strip)
    if beat.get("cover") or not beat.get("nsfw"):
        negatives.extend(SFW_NEG)
    if beat.get("mode") in SCENE_LIKE_MODES:
        negatives.extend(SCENE_NEG)
    # Always keep age locks even when NSFW is on.
    negatives = _unique([sanitize_visual(n) for n in _flatten_tags(negatives)])

    for tag in positive_tags:
        if contains_cjk(tag):
            raise ValueError("prompt must not contain CJK characters")
    positive = ", ".join(positive_tags)
    negative = ", ".join(negatives)
    return positive, negative, locked


def recent_visual_text(history: list[dict], limit: int = 4) -> str:
    """A short cue string for keyword matching only — never added to the prompt."""
    chunks = []
    for item in reversed(history or []):
        if item.get("role") == "scene":
            continue
        text = (item.get("text") or "").strip()
        if not text:
            continue
        chunks.append(text[:200])
        if len(chunks) >= limit:
            break
    return "\n".join(reversed(chunks))


def prompt_contains_chat_dump(positive: str, history: list[dict]) -> bool:
    """Guard used by tests and before send: no long raw chat line may appear."""
    pos = (positive or "").lower()
    for item in history or []:
        text = (item.get("text") or "").strip()
        if len(text) >= 12 and sanitize_visual(text).lower() and sanitize_visual(text).lower() in pos:
            # Short English visual hints typed by the user are allowed;
            # block only longer prose.
            if len(sanitize_visual(text).split()) >= 10:
                return True
    return False


def size_for(mode: str) -> tuple[int, int]:
    if mode == "portrait":
        return ident.PORTRAIT_SIZE
    if mode == "sheet":
        return ident.SHEET_SIZE
    # Mid-full / environmental still, portrait-friendly 3:4. Puppet uses the same crop.
    return (832, 1216)


def _job_dir(job_id: str) -> Path:
    path = SCENE_DIR / job_id
    path.mkdir(parents=True, exist_ok=True)
    return path


def get_job(job_id: str) -> dict | None:
    with jobs_lock:
        job = JOBS.get(job_id)
        return dict(job) if job else None


def public_job(job: dict) -> dict:
    status = job.get("status")
    out = {
        "ok": True,
        "job_id": job.get("job_id"),
        "kind": job.get("kind"),
        "status": status,
        "error": job.get("error"),
        "image_url": job.get("image_url"),
        "images": job.get("images") or [],
        "candidates": job.get("candidates") or [],
        "seed": job.get("seed"),
        "wall_s": job.get("wall_s"),
        "mode": job.get("mode"),
        "used_reference": job.get("used_reference"),
        "reference_kind": job.get("reference_kind"),
        "backend_mode": job.get("backend_mode"),
        "needs_identity": job.get("needs_identity"),
        "character_id": job.get("character_id"),
    }
    hint = str(job.get("hint") or "").strip()
    if hint:
        out["hint"] = hint[:400]
    return out


def scene_image_path(job_id: str) -> Path | None:
    path = SCENE_DIR / job_id / "000.jpg"
    return path if path.is_file() else None


def case_still_prompts(prompt: str) -> tuple[str, str]:
    """SFW txt2img pair for a shared case still. Never reads the companion NSFW switch."""
    scene = sanitize_visual(prompt) or "cliffside inn at night, rain on tall windows, cinematic anime still"
    positive = ", ".join(
        [
            "masterpiece",
            "best quality",
            "sfw",
            "fully clothed",
            "no nudity",
            "no gore",
            "no blood",
            "original characters only",
            scene,
        ]
    )
    negative = ", ".join(
        _unique(
            list(QUALITY_NEG)
            + list(SFW_NEG)
            + [
                "gore",
                "blood",
                "corpse",
                "wound",
                "injury",
                "violent",
                "nsfw",
                "nude",
                "explicit",
                "sexual",
                "bowtie",
                "bow tie",
                "licensed character",
                "official detective costume",
                "watermark",
                "text",
                "logo",
                "loli",
                "shota",
            ]
        )
    )
    return positive, negative


def enqueue_case_still(
    *,
    case_id: str,
    image_id: str,
    prompt: str,
    dest: Path,
    public_url: str,
) -> dict:
    """Queue one shared SFW still. Returns immediately. Does not require a companion identity."""
    if dest.is_file() and dest.stat().st_size > 0:
        return {
            "ok": True,
            "status": "ready",
            "placeholder": False,
            "image_url": public_url,
            "image_id": image_id,
            "nsfw": False,
        }
    status = backend_status()
    if not status.get("ready"):
        return {
            "ok": True,
            "status": "placeholder",
            "placeholder": True,
            "image_url": None,
            "image_id": image_id,
            "nsfw": False,
        }
    positive, negative = case_still_prompts(prompt)
    job_id = uuid.uuid4().hex[:16]
    job = {
        "job_id": job_id,
        "kind": "case_still",
        "mode": "scene",
        "status": "queued",
        "nsfw": False,
        "case_id": case_id,
        "image_id": image_id,
        "positive": positive,
        "negative": negative,
        "dest": str(dest),
        "public_url": public_url,
        "n_images": 1,
        "created": time.time(),
    }
    with jobs_lock:
        JOBS[job_id] = job
    touch_session()
    threading.Thread(target=_run_job, args=(job_id,), name=f"case-still-{job_id}", daemon=True).start()
    out = public_job(job)
    out["placeholder"] = True
    out["image_id"] = image_id
    out["nsfw"] = False
    return out


def start_scene_job(
    *,
    hint: str = "",
    history: list[dict] | None = None,
    cover: bool | None = None,
    complete_cb=None,
    scene_state: dict | None = None,
    mode: str = "scene",
) -> dict:
    """Queue a 呢個場面 or story-synced puppet still. Requires a chosen identity portrait."""
    settings = load_settings()
    character_id = settings["character_id"]
    if not ident.has_anchor(character_id):
        return {
            "ok": False,
            "status": "needs_identity",
            "needs_identity": True,
            "error": ident.public_identity(character_id).get("message"),
        }
    if ILLEGAL_HINT.search(hint or ""):
        return {
            "ok": False,
            "status": "blocked",
            "error": "呢個請求涉及未成年或違法內容，不能出圖。",
        }
    # Reuse the dialogue guard when the pipeline is importable.
    try:
        import pipeline as pipe  # noqa: WPS433

        guard = pipe.guard_user_turn(hint or "呢個場面")
        if guard.get("blocked"):
            return {
                "ok": False,
                "status": "blocked",
                "error": guard.get("public_refusal") or "守衛已攔截呢個出圖請求。",
            }
    except Exception:
        pass

    status = backend_status()
    if not status.get("ready"):
        return {
            "ok": False,
            "status": "unavailable",
            "error": unavailable_message(status),
        }

    job_id = uuid.uuid4().hex[:16]
    nsfw = bool(settings["nsfw"])
    use_cover = settings["cover"] if cover is None else bool(cover)
    if not nsfw:
        use_cover = True
    look = ident.load_look(character_id)
    use_mode = mode if mode in SCENE_LIKE_MODES else "scene"
    # Puppet stills prefer hidden scene-state fields; do not feed the transcript.
    recent = "" if use_mode == "puppet" else recent_visual_text(history or [])
    beat = extract_beat(
        mode=use_mode,
        hint=hint,
        recent_visual_text=recent,
        last=ident.last_beat(character_id),
        look=look,
        style=settings["style"],
        nsfw=nsfw,
        cover=use_cover,
        scene_state=scene_state,
    )
    positive, negative, _locked = beat_to_prompts(look, beat)
    if prompt_contains_chat_dump(positive, history or []):
        # Rebuild without any english_hint that might have been too long.
        beat = extract_beat(
            mode=use_mode,
            hint="",
            recent_visual_text="",
            last=ident.last_beat(character_id),
            look=look,
            style=settings["style"],
            nsfw=nsfw,
            cover=use_cover,
            scene_state=scene_state,
        )
        positive, negative, _locked = beat_to_prompts(look, beat)

    job = {
        "job_id": job_id,
        "kind": "scene",
        "mode": use_mode,
        "status": "queued",
        "character_id": character_id,
        "hint": hint,
        "positive": positive,
        "negative": negative,
        "beat": beat,
        "n_images": 1,
        "complete_cb": complete_cb,
        "created": time.time(),
    }
    with jobs_lock:
        JOBS[job_id] = job
    touch_session()
    threading.Thread(target=_run_job, args=(job_id,), name=f"img-{job_id}", daemon=True).start()
    return public_job(job)


def start_candidate_job(*, count: int = 4, include_sheet: bool = True, complete_cb=None) -> dict:
    """Generate 2–4 3:4 portrait candidates (and one FRONT+3/4 sheet)."""
    settings = load_settings()
    character_id = settings["character_id"]
    count = max(2, min(4, int(count or 4)))
    status = backend_status()
    if not status.get("ready"):
        return {
            "ok": False,
            "status": "unavailable",
            "error": unavailable_message(status),
        }
    job_id = uuid.uuid4().hex[:16]
    look = ident.load_look(character_id)
    # Identity candidates are always modest / SFW, even if the story is NSFW.
    beat = extract_beat(
        mode="portrait",
        hint="",
        recent_visual_text="",
        last=None,
        look=look,
        style=settings["style"] or DEFAULT_STYLE,
        nsfw=False,
        cover=True,
    )
    positive, negative, _ = beat_to_prompts(look, beat)
    sheet_pos = sheet_neg = None
    if include_sheet:
        sheet_beat = extract_beat(
            mode="sheet",
            hint="",
            recent_visual_text="",
            last=None,
            look=look,
            style=settings["style"] or DEFAULT_STYLE,
            nsfw=False,
            cover=True,
        )
        sheet_pos, sheet_neg, _ = beat_to_prompts(look, sheet_beat)
    job = {
        "job_id": job_id,
        "kind": "candidates",
        "mode": "portrait",
        "status": "queued",
        "character_id": character_id,
        "positive": positive,
        "negative": negative,
        "sheet_positive": sheet_pos,
        "sheet_negative": sheet_neg,
        "include_sheet": include_sheet,
        "n_images": count,
        "beat": beat,
        "complete_cb": complete_cb,
        "created": time.time(),
    }
    with jobs_lock:
        JOBS[job_id] = job
    touch_session()
    threading.Thread(target=_run_job, args=(job_id,), name=f"img-{job_id}", daemon=True).start()
    return public_job(job)


def _run_job(job_id: str) -> None:
    with jobs_lock:
        job = JOBS.get(job_id)
        if not job:
            return
        job["status"] = "running"
    touch_session()
    t0 = time.perf_counter()
    acquired = image_lock.acquire(timeout=240)
    if not acquired:
        _fail(job_id, "生圖佇列太久，請再試一次。")
        return
    try:
        if job.get("kind") == "candidates":
            _run_candidates(job)
        elif job.get("kind") == "case_still":
            _run_case_still(job)
        else:
            _run_scene(job)
        job["wall_s"] = round(time.perf_counter() - t0, 2)
        if job.get("status") != "error":
            job["status"] = "done"
            if job.get("kind") == "scene" and job.get("beat"):
                ident.save_last_beat(job["beat"], job.get("character_id") or "lin_wanqing")
        _persist_job(job)
        cb = job.pop("complete_cb", None)
        if cb and job.get("status") == "done":
            try:
                cb(job)
            except Exception:
                pass
    except Exception as exc:
        _fail(job_id, f"出圖失敗：{type(exc).__name__}")
    finally:
        image_lock.release()
        touch_session()


def _fail(job_id: str, message: str) -> None:
    with jobs_lock:
        job = JOBS.get(job_id)
        if not job:
            return
        job["status"] = "error"
        job["error"] = message
    _persist_job(job)
    job.pop("complete_cb", None)


def _persist_job(job: dict) -> None:
    try:
        path = _job_dir(job["job_id"]) / "job.json"
        safe = {k: v for k, v in job.items() if k != "complete_cb"}
        path.write_text(json.dumps(safe, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    except OSError:
        pass


def _run_case_still(job: dict) -> None:
    """Txt2img into the shared case-still cache. No identity reference and no NSFW."""
    dest = Path(job["dest"])
    payload = {
        "prompt": job["positive"],
        "negative": job["negative"],
        "width": 1216,
        "height": 832,
        "steps": 28,
        "cfg": 6.0,
        "n_images": 1,
        "mode": "txt2img",
        "out_dir": str(_job_dir(job["job_id"])),
    }
    result = _backend_generate(payload)
    job["backend_mode"] = result.get("backend_mode") or "txt2img"
    job["used_reference"] = False
    job["nsfw"] = False
    seeds = result.get("seeds") or [result.get("seed")]
    job["seed"] = seeds[0] if seeds else None
    files = [Path(p) for p in result.get("files") or [] if Path(p).is_file()]
    if not files:
        raise RuntimeError("backend returned no image")
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(".jpg.tmp")
    tmp.write_bytes(files[0].read_bytes())
    tmp.replace(dest)
    job["image_url"] = job.get("public_url")
    job["images"] = [job["image_url"]] if job.get("image_url") else []


def _run_scene(job: dict) -> None:
    refs = ident.reference_paths(job["character_id"])
    if not refs.get("primary"):
        job["status"] = "error"
        job["needs_identity"] = True
        job["error"] = ident.public_identity(job["character_id"]).get("message")
        return
    width, height = size_for(job.get("mode") or "scene")
    # Use the face portrait as the identity reference, not the sheet.
    # A close-up or failed sheet at a high IP-Adapter scale copies the crop
    # and hides the room.
    init_image = refs.get("portrait") or refs.get("primary")
    payload = {
        "prompt": job["positive"],
        "negative": job["negative"],
        "width": width,
        "height": height,
        "steps": 28,
        "cfg": 6.0,
        "n_images": 1,
        "mode": "ipadapter",  # backend may fall back to img2img
        "init_image": init_image,
        "ip_adapter_scale": SCENE_IP_ADAPTER_SCALE,
        "denoise": 0.70,
        "out_dir": str(_job_dir(job["job_id"])),
    }
    result = _backend_generate(payload)
    job["backend_mode"] = result.get("backend_mode")
    job["used_reference"] = True
    job["reference_kind"] = "portrait" if refs.get("portrait") else refs.get("kind")
    job["ip_adapter_scale"] = SCENE_IP_ADAPTER_SCALE
    job["seed"] = (result.get("seeds") or [result.get("seed")])[0]
    files = [Path(p) for p in result.get("files") or [] if Path(p).is_file()]
    if not files:
        raise RuntimeError("backend returned no image")
    dest = _job_dir(job["job_id"]) / "000.jpg"
    if files[0] != dest:
        dest.write_bytes(files[0].read_bytes())
    job["image_url"] = f"/api/scene-images/{job['job_id']}.jpg"
    job["images"] = [job["image_url"]]


def _run_candidates(job: dict) -> None:
    width, height = size_for("portrait")
    payload = {
        "prompt": job["positive"],
        "negative": job["negative"],
        "width": width,
        "height": height,
        "steps": 28,
        "cfg": 6.0,
        "n_images": job.get("n_images") or 4,
        "mode": "txt2img",
        "out_dir": str(_job_dir(job["job_id"])),
    }
    result = _backend_generate(payload)
    job["backend_mode"] = result.get("backend_mode") or "txt2img"
    job["used_reference"] = False
    seeds = result.get("seeds") or []
    files = [Path(p) for p in result.get("files") or [] if Path(p).is_file()]
    if len(files) < 2:
        raise RuntimeError("need at least two portrait candidates")
    entries = ident.register_candidates(
        files,
        character_id=job["character_id"],
        kind="portrait",
        seeds=seeds,
        job_id=job["job_id"],
    )
    job["candidates"] = [
        {
            "id": e["id"],
            "url": f"/api/identity/candidates/{e['id']}.jpg",
            "kind": "portrait",
            "seed": e.get("seed"),
        }
        for e in entries
    ]
    job["images"] = [c["url"] for c in job["candidates"]]
    job["seed"] = seeds[0] if seeds else None

    if job.get("include_sheet") and job.get("sheet_positive"):
        try:
            touch_session()
            sheet_payload = {
                "prompt": job["sheet_positive"],
                "negative": job["sheet_negative"],
                "width": ident.SHEET_SIZE[0],
                "height": ident.SHEET_SIZE[1],
                "steps": 28,
                "cfg": 6.0,
                "n_images": 1,
                "mode": "ipadapter",
                "init_image": str(ident.candidate_file(entries[0]["id"], job["character_id"])),
                "denoise": 0.45,
                "out_dir": str(_job_dir(job["job_id"]) / "sheet"),
            }
            sheet = _backend_generate(sheet_payload)
            sfiles = [Path(p) for p in sheet.get("files") or [] if Path(p).is_file()]
            if sfiles:
                # Park beside the first candidate so keep_candidate can copy it
                # if the user picks that one; also store as pending sheet.
                parked = ident.ident_dir(job["character_id"]) / "candidates" / (
                    entries[0]["id"] + "-sheet.jpg"
                )
                parked.write_bytes(sfiles[0].read_bytes())
                job["sheet_pending"] = True
        except Exception:
            # Sheet is helpful but not required to pick a portrait KEEP.
            job["sheet_pending"] = False


def _backend_generate(payload: dict) -> dict:
    touch_session()
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        BACKEND_URL + "/generate",
        data=data,
        method="POST",
        headers={"Content-Type": "application/json", "Accept": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=300) as res:
            raw = res.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = exc.read().decode("utf-8", errors="replace")
        except Exception:
            pass
        raise RuntimeError(f"backend HTTP {exc.code} {detail[:200]}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError("image backend is not reachable") from exc
    body = json.loads(raw) if raw else {}
    if not body.get("ok"):
        raise RuntimeError(body.get("error") or "backend error")
    return body


def scene_history_item(job: dict) -> dict:
    item = {
        "role": "scene",
        "kind": "image",
        "text": "呢個場面",
        "image_url": job.get("image_url"),
        "job_id": job.get("job_id"),
        "used_reference": job.get("used_reference"),
        "reference_kind": job.get("reference_kind"),
    }
    hint = str(job.get("hint") or "").strip()
    if hint:
        item["hint"] = hint[:400]
    return item
