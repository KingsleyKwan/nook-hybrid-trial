#!/usr/bin/env python3
"""PIN gate for phone access via Cloudflare Tunnel.

Direct visits from this computer (127.0.0.1) stay unlocked so the desktop
preview still works. Requests arriving through the tunnel must enter a PIN.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import time
from http.cookies import SimpleCookie
from pathlib import Path

COOKIE_NAME = "nook_trial_session"
SESSION_TTL_S = 7 * 24 * 3600
MAX_ATTEMPTS = 8
ATTEMPT_WINDOW_S = 15 * 60

SECRET_DIR = Path(os.environ.get("NOOK_HYBRID_SECRET_DIR", str(Path.home() / ".config" / "nook-hybrid-ui")))
PIN_PATH = SECRET_DIR / "access.pin"
KEY_PATH = SECRET_DIR / "session.key"
DEMO_PINS_PATH = SECRET_DIR / "demo-pins.json"

_attempt: dict[str, list[float]] = {}
_lock_note = None


def _ensure_secret_dir() -> None:
    SECRET_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)


def session_key() -> bytes:
    _ensure_secret_dir()
    if not KEY_PATH.exists():
        KEY_PATH.write_bytes(secrets.token_bytes(32))
        KEY_PATH.chmod(0o600)
    return KEY_PATH.read_bytes()


def load_or_create_pin() -> str:
    _ensure_secret_dir()
    if PIN_PATH.exists():
        pin = PIN_PATH.read_text(encoding="utf-8").strip()
        if pin:
            return pin
    # 8-char, no confusing characters
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    pin = "".join(secrets.choice(alphabet) for _ in range(8))
    PIN_PATH.write_text(pin + "\n", encoding="utf-8")
    PIN_PATH.chmod(0o600)
    return pin


def pin_hash() -> str:
    return hashlib.sha256(load_or_create_pin().encode("utf-8")).hexdigest()


def load_demo_accounts() -> list[dict]:
    """Demo PIN metadata from SECRET_DIR. Never returns plaintext PINs."""
    if not DEMO_PINS_PATH.exists():
        return []
    try:
        import json
        data = json.loads(DEMO_PINS_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    accounts = data.get("accounts") if isinstance(data, dict) else data
    if not isinstance(accounts, list):
        return []
    out = []
    for acc in accounts:
        if not isinstance(acc, dict):
            continue
        aid = str(acc.get("id") or "").strip()
        digest = str(acc.get("pin_sha256") or "").strip().lower()
        if not aid or len(digest) != 64:
            continue
        out.append({
            "id": aid,
            "label": acc.get("label") or aid,
            "pin_sha256": digest,
            "mode": acc.get("mode") or "case",
            "case_id": acc.get("case_id") or "sea-mist-inn",
            "nsfw": False,
        })
    return out


def owner_account() -> dict:
    return {
        "id": "owner",
        "label": "主人",
        "mode": "companion",
        "case_id": None,
        "nsfw": None,
    }


def _sha256_hex(text: str) -> str:
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()


def resolve_pin(candidate: str) -> dict | None:
    pin = (candidate or "").strip()
    if not pin:
        return None
    left = _sha256_hex(pin)
    if hmac.compare_digest(left, pin_hash()):
        return owner_account()
    for acc in load_demo_accounts():
        expected = acc.get("pin_sha256") or ""
        if expected and hmac.compare_digest(left, expected):
            return acc
    return None


def check_pin(candidate: str) -> bool:
    return resolve_pin(candidate) is not None


def _clean_account_id(account_id: str | None) -> str:
    raw = account_id or "owner"
    cleaned = "".join(ch for ch in raw if ch.isalnum() or ch in {"-", "_"})
    return cleaned or "owner"


def issue_session(account_id: str = "owner") -> str:
    exp = str(int(time.time()) + SESSION_TTL_S)
    acct = _clean_account_id(account_id)
    msg = f"{exp}.{acct}"
    sig = hmac.new(session_key(), msg.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{msg}.{sig}"


def session_account_id(token: str | None) -> str | None:
    if not token or "." not in token:
        return None
    parts = token.split(".")
    # Legacy tokens were exp.sig (owner). New tokens are exp.account.sig.
    if len(parts) == 2:
        exp, sig = parts
        acct = "owner"
        msg = exp
    elif len(parts) == 3:
        exp, acct, sig = parts
        acct = _clean_account_id(acct)
        msg = f"{exp}.{acct}"
    else:
        return None
    try:
        if int(exp) < time.time():
            return None
    except ValueError:
        return None
    expect = hmac.new(session_key(), msg.encode("utf-8"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig, expect):
        return None
    return acct


def valid_session(token: str | None) -> bool:
    return session_account_id(token) is not None


def account_for_handler(handler) -> dict:
    """Identify the signed-in account. Loopback preview stays the owner."""
    if not is_tunnel_request(handler):
        return owner_account()
    aid = session_account_id(cookie_from(handler))
    if not aid or aid == "owner":
        return owner_account()
    for acc in load_demo_accounts():
        if acc.get("id") == aid:
            return acc
    # A signed non-owner id missing from demo-pins.json must not inherit
    # the owner companion history, identity, or memory.
    return {
        "id": _clean_account_id(aid),
        "label": aid,
        "mode": "invalid",
        "case_id": None,
        "nsfw": False,
    }


def is_tunnel_request(handler) -> bool:
    if handler.headers.get("CF-Ray") or handler.headers.get("CF-Connecting-IP"):
        return True
    proto = (handler.headers.get("X-Forwarded-Proto") or "").split(",")[0].strip().lower()
    host = (handler.headers.get("Host") or "").split(":")[0].lower()
    if proto == "https" and host.endswith(".trycloudflare.com"):
        return True
    if host.endswith(".proxy.runpod.net") or host.endswith(".runpod.net"):
        return True
    # When the UI is intentionally public (Runpod proxy), require the PIN
    # for every non-loopback client, even if proxy headers are stripped.
    if os.environ.get("NOOK_HYBRID_UI_REQUIRE_PIN", "").strip().lower() in {"1", "true", "yes"}:
        addr = handler.client_address[0] if handler.client_address else ""
        if addr not in {"127.0.0.1", "::1", "localhost"}:
            return True
    return False


def cookie_from(handler) -> str | None:
    raw = handler.headers.get("Cookie") or ""
    jar = SimpleCookie()
    try:
        jar.load(raw)
    except Exception:
        return None
    morsel = jar.get(COOKIE_NAME)
    return morsel.value if morsel else None


def authorized(handler) -> bool:
    if not is_tunnel_request(handler):
        return True
    return valid_session(cookie_from(handler))


def client_key(handler) -> str:
    return (
        handler.headers.get("CF-Connecting-IP")
        or (handler.headers.get("X-Forwarded-For") or "").split(",")[0].strip()
        or handler.client_address[0]
    )


def too_many_attempts(handler) -> bool:
    key = client_key(handler)
    now = time.time()
    hits = [t for t in _attempt.get(key, []) if now - t < ATTEMPT_WINDOW_S]
    _attempt[key] = hits
    return len(hits) >= MAX_ATTEMPTS


def record_attempt(handler) -> None:
    key = client_key(handler)
    _attempt.setdefault(key, []).append(time.time())


def cookie_header(token: str, secure: bool) -> str:
    parts = [
        f"{COOKIE_NAME}={token}",
        "Path=/",
        "HttpOnly",
        "SameSite=Lax",
        f"Max-Age={SESSION_TTL_S}",
    ]
    if secure:
        parts.append("Secure")
    return "; ".join(parts)


def request_is_https(handler) -> bool:
    proto = (handler.headers.get("X-Forwarded-Proto") or "").split(",")[0].strip().lower()
    return proto == "https" or is_tunnel_request(handler)
