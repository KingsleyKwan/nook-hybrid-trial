#!/usr/bin/env python3
"""Per-character visual identity for the hybrid-trial image path.

A chosen 3:4 portrait plus a FRONT+3/4 sheet is the identity anchor.
Later portraits, 呢個場面, manga, and video stills should image-edit
against that sheet — not start from a fresh text-to-image prompt.

This module stores and serves anchors. It does not call the GPU itself.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent
LOOKS = ROOT / "looks"
LOGS = ROOT / "logs"
IDENT_ROOT = LOGS / "identity"

ALLOWED_IDS = {"lin_wanqing"}
DEFAULT_CHARACTER = "lin_wanqing"

# 換圖 / shelf portraits: 3:4 head-and-shoulders.
PORTRAIT_SIZE = (768, 1024)
# FRONT + 3/4 identity sheet (two views, no labels).
SHEET_SIZE = (1536, 768)

_lock = threading.Lock()


def _now() -> str:
    try:
        import pipeline as pipe  # noqa: WPS433

        return pipe.now_hkt()
    except Exception:
        os.environ.setdefault("TZ", "Asia/Hong_Kong")
        return time.strftime("%Y-%m-%d %H:%M:%S HKT")


def looks_path(character_id: str = DEFAULT_CHARACTER) -> Path:
    return LOOKS / f"{character_id}.json"


def load_look(character_id: str = DEFAULT_CHARACTER) -> dict:
    if character_id not in ALLOWED_IDS:
        raise ValueError("unknown character")
    raw = json.loads(looks_path(character_id).read_text(encoding="utf-8"))
    if int(raw.get("age") or 0) < 18 or raw.get("band") != "大人":
        raise ValueError("identity look must be an adult (18+) seed")
    return raw


def ident_dir(character_id: str = DEFAULT_CHARACTER) -> Path:
    path = IDENT_ROOT / character_id
    path.mkdir(parents=True, exist_ok=True)
    (path / "candidates").mkdir(parents=True, exist_ok=True)
    (path / "uploads").mkdir(parents=True, exist_ok=True)
    return path


def meta_path(character_id: str = DEFAULT_CHARACTER) -> Path:
    return ident_dir(character_id) / "meta.json"


def load_meta(character_id: str = DEFAULT_CHARACTER) -> dict:
    path = meta_path(character_id)
    if not path.exists():
        return {
            "character_id": character_id,
            "has_portrait": False,
            "has_sheet": False,
            "source": None,
            "picked_at": None,
            "portrait_rel": None,
            "sheet_rel": None,
            "last_beat": None,
            "candidates": [],
        }
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    data.setdefault("character_id", character_id)
    data.setdefault("has_portrait", False)
    data.setdefault("has_sheet", False)
    data.setdefault("source", None)
    data.setdefault("picked_at", None)
    data.setdefault("portrait_rel", None)
    data.setdefault("sheet_rel", None)
    data.setdefault("last_beat", None)
    data.setdefault("candidates", [])
    return data


def save_meta(meta: dict, character_id: str = DEFAULT_CHARACTER) -> None:
    path = meta_path(character_id)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def portrait_file(character_id: str = DEFAULT_CHARACTER) -> Path:
    return ident_dir(character_id) / "portrait.jpg"


def sheet_file(character_id: str = DEFAULT_CHARACTER) -> Path:
    return ident_dir(character_id) / "sheet.jpg"


def has_portrait(character_id: str = DEFAULT_CHARACTER) -> bool:
    return portrait_file(character_id).is_file() and portrait_file(character_id).stat().st_size > 0


def has_sheet(character_id: str = DEFAULT_CHARACTER) -> bool:
    return sheet_file(character_id).is_file() and sheet_file(character_id).stat().st_size > 0


def has_anchor(character_id: str = DEFAULT_CHARACTER) -> bool:
    """呢個場面 may run only when a chosen portrait (the KEEP) exists."""
    return has_portrait(character_id)


def public_identity(character_id: str = DEFAULT_CHARACTER) -> dict:
    look = load_look(character_id)
    meta = load_meta(character_id)
    portrait = has_portrait(character_id)
    sheet = has_sheet(character_id)
    return {
        "ok": True,
        "character_id": character_id,
        "name_zh": look.get("name_zh"),
        "age": look.get("age"),
        "band": look.get("band"),
        "default_style": look.get("default_style"),
        "has_portrait": portrait,
        "has_sheet": sheet,
        "ready_for_scene": portrait,
        "source": meta.get("source"),
        "picked_at": meta.get("picked_at"),
        "portrait_url": "/api/identity/portrait.jpg" if portrait else None,
        "sheet_url": "/api/identity/sheet.jpg" if sheet else None,
        "locked_traits": (look.get("identity_lock") or {}).get("locked_traits") or [],
        "message": (
            None
            if portrait
            else "先揀一幅樣貌作身份錨（生成 2–4 幅候選，或上傳一張清晰成人肖像），先可以出「呢個場面」。"
        ),
    }


def reference_paths(character_id: str = DEFAULT_CHARACTER) -> dict:
    """Preferred reference for image-edit: sheet if present, else portrait."""
    out = {"portrait": None, "sheet": None, "primary": None, "kind": None}
    if has_sheet(character_id):
        out["sheet"] = str(sheet_file(character_id))
    if has_portrait(character_id):
        out["portrait"] = str(portrait_file(character_id))
    if out["sheet"]:
        out["primary"] = out["sheet"]
        out["kind"] = "sheet"
    elif out["portrait"]:
        out["primary"] = out["portrait"]
        out["kind"] = "portrait"
    return out


def list_candidates(character_id: str = DEFAULT_CHARACTER) -> list[dict]:
    meta = load_meta(character_id)
    items = []
    for c in meta.get("candidates") or []:
        if not isinstance(c, dict):
            continue
        path = ident_dir(character_id) / c.get("rel", "")
        if path.is_file():
            items.append(
                {
                    "id": c.get("id"),
                    "url": f"/api/identity/candidates/{c.get('id')}.jpg",
                    "kind": c.get("kind") or "portrait",
                    "seed": c.get("seed"),
                }
            )
    return items


_SAFE_CAND_ID = re.compile(r"^[a-f0-9]{8,32}$")


def candidate_file(candidate_id: str, character_id: str = DEFAULT_CHARACTER) -> Path | None:
    if not _SAFE_CAND_ID.match(candidate_id or ""):
        return None
    meta = load_meta(character_id)
    for c in meta.get("candidates") or []:
        if c.get("id") == candidate_id:
            path = ident_dir(character_id) / c.get("rel", "")
            return path if path.is_file() else None
    # Also allow a direct path under candidates/
    direct = ident_dir(character_id) / "candidates" / f"{candidate_id}.jpg"
    return direct if direct.is_file() else None


def register_candidates(
    files: list[Path],
    *,
    character_id: str = DEFAULT_CHARACTER,
    kind: str = "portrait",
    seeds: list | None = None,
    job_id: str | None = None,
) -> list[dict]:
    """Record newly generated candidate JPEGs for the KEEP picker."""
    meta = load_meta(character_id)
    entries = []
    for i, src in enumerate(files):
        cid = uuid.uuid4().hex[:16]
        rel = Path("candidates") / f"{cid}.jpg"
        dest = ident_dir(character_id) / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(src.read_bytes())
        entry = {
            "id": cid,
            "rel": str(rel),
            "kind": kind,
            "seed": (seeds[i] if seeds and i < len(seeds) else None),
            "job_id": job_id,
        }
        entries.append(entry)
    # Keep only the latest batch visible (plus any leftover files).
    meta["candidates"] = entries
    meta["candidate_job_id"] = job_id
    save_meta(meta, character_id)
    return entries


def keep_candidate(candidate_id: str, character_id: str = DEFAULT_CHARACTER) -> dict:
    """Save the picked 3:4 portrait as the identity anchor."""
    src = candidate_file(candidate_id, character_id)
    if src is None:
        return {"ok": False, "error": "找不到呢幅候選圖。"}
    dest = portrait_file(character_id)
    dest.write_bytes(src.read_bytes())
    meta = load_meta(character_id)
    meta["has_portrait"] = True
    meta["portrait_rel"] = "portrait.jpg"
    meta["source"] = "keep"
    meta["picked_candidate"] = candidate_id
    meta["picked_at"] = _now()
    # If this batch also produced a sheet with a matching stem, copy it;
    # otherwise the next sheet job can fill sheet.jpg.
    maybe_sheet = src.with_name(src.stem + "-sheet.jpg")
    if maybe_sheet.is_file():
        sheet_file(character_id).write_bytes(maybe_sheet.read_bytes())
        meta["has_sheet"] = True
        meta["sheet_rel"] = "sheet.jpg"
        meta["sheet_source"] = "keep"
    save_meta(meta, character_id)
    return public_identity(character_id)


def keep_upload(
    data: bytes,
    *,
    content_type: str = "image/jpeg",
    character_id: str = DEFAULT_CHARACTER,
    as_sheet: bool = False,
) -> dict:
    """Save an uploaded adult portrait (or sheet) as the identity anchor."""
    if not data or len(data) < 32:
        return {"ok": False, "error": "檔案是空的。"}
    if len(data) > 6 * 1024 * 1024:
        return {"ok": False, "error": "檔案太大（上限 6MB）。"}
    kind = _sniff_image(data, content_type)
    if kind is None:
        return {"ok": False, "error": "只接受 JPEG、PNG 或 WebP 圖片。"}
    folder = ident_dir(character_id) / "uploads"
    folder.mkdir(parents=True, exist_ok=True)
    raw_path = folder / f"{uuid.uuid4().hex[:16]}.{kind}"
    raw_path.write_bytes(data)
    jpeg = _to_jpeg(raw_path, PORTRAIT_SIZE if not as_sheet else SHEET_SIZE)
    if jpeg is None:
        return {"ok": False, "error": "讀唔到呢張圖，請換一張清晰肖像再試。"}
    meta = load_meta(character_id)
    if as_sheet:
        sheet_file(character_id).write_bytes(jpeg)
        meta["has_sheet"] = True
        meta["sheet_rel"] = "sheet.jpg"
        meta["sheet_source"] = "upload"
        if not has_portrait(character_id):
            # Also derive a usable portrait crop later; for now copy as portrait.
            portrait_file(character_id).write_bytes(jpeg)
            meta["has_portrait"] = True
            meta["portrait_rel"] = "portrait.jpg"
            meta["source"] = "upload-sheet"
    else:
        portrait_file(character_id).write_bytes(jpeg)
        meta["has_portrait"] = True
        meta["portrait_rel"] = "portrait.jpg"
        meta["source"] = "upload"
    meta["picked_at"] = _now()
    save_meta(meta, character_id)
    return public_identity(character_id)


def record_sheet(src: Path, character_id: str = DEFAULT_CHARACTER, source: str = "generate") -> dict:
    if not src.is_file():
        return {"ok": False, "error": "沒有身份表圖片。"}
    sheet_file(character_id).write_bytes(src.read_bytes())
    meta = load_meta(character_id)
    meta["has_sheet"] = True
    meta["sheet_rel"] = "sheet.jpg"
    meta["sheet_source"] = source
    meta["sheet_at"] = _now()
    save_meta(meta, character_id)
    return public_identity(character_id)


def save_last_beat(beat: dict, character_id: str = DEFAULT_CHARACTER) -> None:
    with _lock:
        meta = load_meta(character_id)
        meta["last_beat"] = beat
        save_meta(meta, character_id)


def last_beat(character_id: str = DEFAULT_CHARACTER) -> dict | None:
    beat = load_meta(character_id).get("last_beat")
    return beat if isinstance(beat, dict) else None


def _sniff_image(data: bytes, content_type: str) -> str | None:
    if data.startswith(b"\xff\xd8"):
        return "jpg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    ct = (content_type or "").split(";")[0].strip().lower()
    return {"image/jpeg": "jpg", "image/jpg": "jpg", "image/png": "png", "image/webp": "webp"}.get(ct)


def _to_jpeg(src: Path, size: tuple[int, int]) -> bytes | None:
    """Convert and letterbox-crop toward a 3:4 (or sheet) JPEG if Pillow is present.

    If Pillow is missing (box without the image venv), store the original
    bytes only when the file is already JPEG; otherwise fail gracefully.
    """
    try:
        from PIL import Image  # type: ignore
    except Exception:
        if src.suffix.lower() in {".jpg", ".jpeg"}:
            return src.read_bytes()
        return None
    try:
        im = Image.open(src)
        im = im.convert("RGB")
    except Exception:
        return None
    tw, th = size
    # Cover-crop toward the top (face-first) for portraits; center for sheets.
    src_w, src_h = im.size
    target_ratio = tw / th
    src_ratio = src_w / src_h if src_h else 1
    if src_ratio > target_ratio:
        new_w = int(src_h * target_ratio)
        left = max(0, (src_w - new_w) // 2)
        im = im.crop((left, 0, left + new_w, src_h))
    else:
        new_h = int(src_w / target_ratio)
        # Bias up so hair/face stay in frame.
        top = max(0, int((src_h - new_h) * 0.15))
        if top + new_h > src_h:
            top = max(0, src_h - new_h)
        im = im.crop((0, top, src_w, top + new_h))
    im = im.resize((tw, th), Image.Resampling.LANCZOS)
    import io

    buf = io.BytesIO()
    im.save(buf, format="JPEG", quality=90, optimize=True)
    return buf.getvalue()
