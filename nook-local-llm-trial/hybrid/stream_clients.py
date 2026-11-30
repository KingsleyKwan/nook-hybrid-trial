#!/usr/bin/env python3
"""Streaming clients for the hybrid writer: xAI HTTP API and local llama-server.

Never logs or writes API key values. The Grok CLI remains the fallback when
no key is present (see pipeline.call_grok).
"""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Callable, Iterator

# Stay under the ~100s Runpod proxy window, leaving room to flush SSE.
STREAM_BUDGET_S = 85
XAI_URL = os.environ.get("XAI_API_URL", "https://api.x.ai/v1/chat/completions").rstrip("/")
XAI_MODEL = os.environ.get("XAI_MODEL", "grok-3")
TOKEN_CB = Callable[[str], None]

SECRET_FILENAMES = (
    "xai.api.key",
    "xai_api_key",
    "XAI_API_KEY",
    "grok.api.key",
    "grok_api_key",
    "GROK_API_KEY",
)
ENV_NAMES = ("XAI_API_KEY", "GROK_API_KEY", "XAI_KEY", "XAI_TOKEN")


def _secret_dirs() -> list[Path]:
    dirs: list[Path] = []
    for raw in (
        os.environ.get("SECRET_DIR"),
        os.environ.get("NOOK_SECRET_DIR"),
        "/home/box/.config/nook-hybrid-ui",
        "/workspace/nook-local-llm-trial/secrets",
        "/workspace/nook-runpod-bootstrap/secrets",
    ):
        if not raw:
            continue
        path = Path(raw)
        if path.is_dir() and path not in dirs:
            dirs.append(path)
    return dirs


def load_xai_api_key() -> str:
    """Return the key string or "". Never print the value."""
    for name in ENV_NAMES:
        val = (os.environ.get(name) or "").strip()
        if val:
            return val
    for folder in _secret_dirs():
        for name in SECRET_FILENAMES:
            path = folder / name
            try:
                if path.is_file():
                    val = path.read_text(encoding="utf-8").strip()
                    if val:
                        return val
            except OSError:
                continue
    return ""


def xai_key_present() -> bool:
    return bool(load_xai_api_key())


def _iter_sse_lines(resp) -> Iterator[str]:
    buf = b""
    while True:
        chunk = resp.read(1024)
        if not chunk:
            if buf:
                yield buf.decode("utf-8", "replace")
            break
        buf += chunk
        while b"\n" in buf:
            line, buf = buf.split(b"\n", 1)
            yield line.decode("utf-8", "replace")


def _delta_from_chunk(obj: dict) -> str:
    choices = obj.get("choices") or []
    if not choices or not isinstance(choices[0], dict):
        return ""
    ch = choices[0]
    delta = ch.get("delta") or {}
    if isinstance(delta, dict):
        content = delta.get("content")
        if isinstance(content, str):
            return content
    message = ch.get("message") or {}
    if isinstance(message, dict) and isinstance(message.get("content"), str):
        return message["content"]
    if isinstance(ch.get("text"), str):
        return ch["text"]
    return ""


def call_xai_chat(
    system: str,
    user: str,
    *,
    on_token: TOKEN_CB | None = None,
    timeout_s: int = STREAM_BUDGET_S,
    model: str | None = None,
    max_tokens: int = 900,
    temperature: float = 0.8,
) -> dict:
    """Stream a chat completion from the xAI HTTP API. Tokens go to on_token.

    The full text is always buffered and returned, so the caller can classify
    before showing anything if needed.
    """
    key = load_xai_api_key()
    if not key:
        return {
            "ok_process": False,
            "error": "no_xai_key",
            "text": "",
            "wall_s": 0.0,
            "source": "xai_api",
        }
    payload = json.dumps(
        {
            "model": model or XAI_MODEL,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "stream": True,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        XAI_URL,
        data=payload,
        headers={
            "Content-Type": "application/json",
            "Authorization": "Bearer " + key,
            "Accept": "text/event-stream",
        },
        method="POST",
    )
    t0 = time.perf_counter()
    text_parts: list[str] = []
    err = None
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            for raw_line in _iter_sse_lines(resp):
                line = raw_line.strip()
                if not line or line.startswith(":"):
                    continue
                if line.startswith("data:"):
                    data = line[5:].strip()
                else:
                    data = line
                if data == "[DONE]":
                    break
                try:
                    obj = json.loads(data)
                except json.JSONDecodeError:
                    continue
                if isinstance(obj, dict) and obj.get("error"):
                    err = "xai_error"
                    break
                piece = _delta_from_chunk(obj) if isinstance(obj, dict) else ""
                if piece:
                    text_parts.append(piece)
                    if on_token:
                        on_token(piece)
    except urllib.error.HTTPError as exc:
        # Do not include response body; it may echo request metadata.
        err = f"http_{exc.code}"
    except urllib.error.URLError:
        err = "network"
    except TimeoutError:
        err = "timeout"
    except Exception:
        err = "xai_failed"
    wall = time.perf_counter() - t0
    text = "".join(text_parts).strip()
    return {
        "ok_process": bool(text) and err is None,
        "error": err,
        "text": text,
        "wall_s": wall,
        "source": "xai_api",
        "model": model or XAI_MODEL,
    }


def call_local_stream(
    system: str,
    user: str,
    *,
    base: str,
    on_token: TOKEN_CB | None = None,
    max_tokens: int = 350,
    temperature: float = 0.8,
    timeout_s: int = 360,
    model: str = "qwen2.5-7b-instruct-q4_k_m",
) -> dict:
    """Stream tokens from llama-server's OpenAI-compatible endpoint."""
    payload = json.dumps(
        {
            "model": model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "max_tokens": max_tokens,
            "temperature": temperature,
            "stream": True,
            "chat_template_kwargs": {"enable_thinking": False},
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        base.rstrip("/") + "/v1/chat/completions",
        data=payload,
        headers={"Content-Type": "application/json", "Accept": "text/event-stream"},
        method="POST",
    )
    t0 = time.perf_counter()
    text_parts: list[str] = []
    err = None
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            for raw_line in _iter_sse_lines(resp):
                line = raw_line.strip()
                if not line or line.startswith(":"):
                    continue
                if line.startswith("data:"):
                    data = line[5:].strip()
                else:
                    data = line
                if data == "[DONE]":
                    break
                try:
                    obj = json.loads(data)
                except json.JSONDecodeError:
                    continue
                piece = _delta_from_chunk(obj) if isinstance(obj, dict) else ""
                if piece:
                    text_parts.append(piece)
                    if on_token:
                        on_token(piece)
    except Exception as exc:
        err = type(exc).__name__
    wall = time.perf_counter() - t0
    text = "".join(text_parts).strip()
    return {
        "ok_process": bool(text) and err is None,
        "error": err,
        "text": text,
        "wall_s": wall,
        "source": "local_stream",
        "timings": {},
        "usage": {},
    }


def looks_safe_to_stream(buffer: str, classify_fn) -> bool:
    """True when the buffered prefix is clearly not a policy refusal.

    Used to start forwarding mid-generation. Conservative: short or
    apology-like prefixes stay buffered.
    """
    text = (buffer or "").strip()
    if len(text) < 24:
        return False
    clf = classify_fn(text)
    if not clf.get("ok"):
        return False
    # If the start still looks like an assistant apology, keep buffering.
    low = text[:80].lower()
    if low.startswith(("sorry", "i'm sorry", "i am sorry", "抱歉", "對不起", "对不起", "不好意思")):
        return False
    return True


def chunk_text(text: str, size: int = 24) -> list[str]:
    """Split a finished turn into a few SSE-friendly pieces (CLI fallback)."""
    raw = text or ""
    if not raw:
        return []
    if len(raw) <= size * 2:
        return [raw]
    parts: list[str] = []
    buf = ""
    for ch in raw:
        buf += ch
        if len(buf) >= size and ch in "。！？!?，、\n」":
            parts.append(buf)
            buf = ""
        elif len(buf) >= size * 2:
            parts.append(buf)
            buf = ""
    if buf:
        parts.append(buf)
    return parts
