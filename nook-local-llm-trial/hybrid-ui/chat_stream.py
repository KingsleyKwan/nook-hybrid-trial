#!/usr/bin/env python3
"""Turn-level streaming helpers for /api/chat.

The HTTP handler decides SSE vs JSON. This module yields event dicts and
runs the hybrid writer: Grok writes the whole turn first (unless the
reader picked the local model). If that turn is not usable, local drafts
the whole turn and Grok proofreads. Tokens from two models are never
spliced into one sentence. Policy refusals are buffered and not shown.
"""
from __future__ import annotations

from pathlib import Path
from typing import Callable, Iterator

import pipeline as pipe
from stream_clients import STREAM_BUDGET_S, chunk_text, looks_safe_to_stream

WriterId = str

WRITERS = (
    {"id": "grok", "label": "Grok 主筆", "hint": "主寫"},
    {"id": "local", "label": "本機 7B", "hint": "較快"},
)
WRITER_IDS = {w["id"] for w in WRITERS}

STATUS_GROK = "Grok 主筆撰寫中……"
STATUS_LOCAL = "本機 7B 撰寫中……"
STATUS_FALLBACK = "改用本機起草……"
STATUS_PROOF = "校對緊……"
STATUS_START = "對緊稿……"


def normalize_writer(value: object) -> WriterId:
    raw = str(value or "").strip().lower()
    if raw in {"local", "qwen", "qwen2.5", "qwen2.5-7b", "7b", "本機", "本機7b", "本機 7b"}:
        return "local"
    return "grok"


def public_writers() -> list[dict]:
    return [dict(w) for w in WRITERS]


def wants_sse(headers: dict | None, payload: dict | None) -> bool:
    accept = ""
    if headers:
        for key, val in headers.items():
            if str(key).lower() == "accept":
                accept = str(val or "").lower()
                break
    if "text/event-stream" in accept:
        return True
    if isinstance(payload, dict) and payload.get("stream") in (True, 1, "1", "true", "yes"):
        return True
    return False


def format_sse(event: str, data: dict | str | None = None) -> bytes:
    import json

    if event == "ping":
        return b": ping\n\n"
    if isinstance(data, str):
        body = data
    else:
        body = json.dumps(data or {}, ensure_ascii=False)
    lines = [f"event: {event}", f"data: {body}", ""]
    return ("\n".join(lines) + "\n").encode("utf-8")


def _classify(text: str) -> dict:
    return pipe.classify_model_output(text or "")


def _usable(rec: dict) -> bool:
    text = (rec.get("text") or "").strip()
    clf = _classify(text)
    return bool(rec.get("ok_process")) and clf.get("ok") and bool(text)


def visible_preview(text: str) -> str:
    """Drop private sidecars so they never enter the bubble mid-stream."""
    raw = text or ""
    try:
        import long_term_memory as ltm
        raw, _, _ = ltm.strip_private_sidecars(raw)
    except Exception:
        pass
    try:
        import case_engine as ce
        raw, _ = ce.extract_case_sidecar(raw)
    except Exception:
        pass
    try:
        import story_status as ststatus
        raw, _ = ststatus.parse_status_sidecar(raw)
    except Exception:
        pass
    return raw.strip()


def iter_chunks_as_deltas(text: str) -> Iterator[dict]:
    for part in chunk_text(text or "", size=28):
        if part:
            yield {"event": "delta", "data": {"text": part}}


def write_hybrid_turn(
    *,
    system: str,
    writer_user: str,
    local_system: str,
    local_user: str,
    proof_system: str,
    proof_user_fn: Callable[[str], str],
    writer: WriterId,
    case_dir: Path,
    rec: dict,
    local_max_tokens: int = 350,
    on_activity: Callable[[], None] | None = None,
) -> Iterator[dict]:
    """Fill rec with path/final_text and yield status + delta events.

    The final usable text is in rec['final_text']. Deltas already emitted
    for that text are tracked in rec['streamed_text'].
    """
    writer = normalize_writer(writer)
    rec.setdefault("stages", {})
    rec["streamed_text"] = ""
    rec["writer"] = writer
    yield {"event": "status", "data": {"text": STATUS_START, "stage": "start"}}
    if on_activity:
        on_activity()

    def _note_streamed(piece: str) -> None:
        rec["streamed_text"] = (rec.get("streamed_text") or "") + piece

    def _emit_remaining(text: str) -> Iterator[dict]:
        already = rec.get("streamed_text") or ""
        text = visible_preview(text)
        if text.startswith(already):
            rest = text[len(already):]
        elif already:
            # Should not happen; do not splice a different draft onto
            # already-sent tokens.
            rest = ""
        else:
            rest = text
        if rest:
            for ev in iter_chunks_as_deltas(rest):
                _note_streamed(ev["data"]["text"])
                yield ev

    def _call_grok_events(tag: str, sys_p: str, user_p: str):
        """Run Grok in a thread and yield pings until it finishes. Last yield is ('result', rec)."""
        import queue
        import threading

        if on_activity:
            on_activity()
        q: "queue.Queue[tuple[str, object]]" = queue.Queue()

        def _worker() -> None:
            try:
                q.put(("result", pipe.call_grok_chat(sys_p, user_p, case_dir, tag, timeout_s=STREAM_BUDGET_S)))
            except Exception as exc:
                q.put(("result", {"ok_process": False, "error": repr(exc), "text": "", "source": "error"}))

        threading.Thread(target=_worker, name=f"grok-{tag}", daemon=True).start()
        while True:
            try:
                kind, payload = q.get(timeout=8)
            except queue.Empty:
                yield {"event": "ping"}
                if on_activity:
                    on_activity()
                continue
            yield {"event": "_grok_result", "data": payload}
            return

    def _call_local(sys_p: str, user_p: str, on_token=None) -> dict:
        if on_activity:
            on_activity()
        try:
            start_info = pipe.ensure_local()
            rec.setdefault("stages", {})
            rec["stages"]["local_start"] = {
                "already_running": start_info.get("already_running"),
                "start_to_health_s": start_info.get("start_to_health_s"),
            }
        except Exception as exc:
            return {"ok_process": False, "error": f"local start failed: {exc!r}", "text": "", "wall_s": 0}
        try:
            return pipe.call_local_stream(
                sys_p,
                user_p,
                max_tokens=local_max_tokens,
                on_token=on_token,
            )
        except Exception as exc:
            return {"ok_process": False, "error": f"local draft failed: {exc!r}", "text": "", "wall_s": 0}

    # --- reader picked local: local is the writer, no Grok splice/proof ---
    if writer == "local":
        import queue
        import threading

        yield {"event": "status", "data": {"text": STATUS_LOCAL, "stage": "local_write"}}
        token_q: "queue.Queue[tuple[str, object]]" = queue.Queue()

        def _on_token(piece: str) -> None:
            token_q.put(("token", piece))

        def _worker() -> None:
            try:
                token_q.put(("done", _call_local(local_system, local_user, on_token=_on_token)))
            except Exception as exc:
                token_q.put(("done", {"ok_process": False, "error": repr(exc), "text": ""}))

        threading.Thread(target=_worker, name="local-write-stream", daemon=True).start()
        buffer = ""
        released = False
        local: dict | None = None
        while local is None:
            try:
                kind, payload = token_q.get(timeout=8)
            except queue.Empty:
                yield {"event": "ping"}
                if on_activity:
                    on_activity()
                continue
            if kind == "token":
                buffer += str(payload or "")
                if released:
                    piece = str(payload or "")
                    if piece:
                        _note_streamed(piece)
                        yield {"event": "delta", "data": {"text": piece}}
                elif looks_safe_to_stream(buffer, _classify):
                    released = True
                    yield from _emit_remaining(buffer)
            else:
                local = payload if isinstance(payload, dict) else {"text": buffer, "ok_process": True}
        text = (local.get("text") or buffer or "").strip()
        clf = _classify(text)
        rec["stages"]["local_draft"] = {
            "wall_s": local.get("wall_s"),
            "classification": clf,
            "error": local.get("error"),
            "source": local.get("source"),
        }
        rec["stages"]["grok_write"] = {"skipped": True, "reason": "writer_local"}
        rec["stages"]["grok_proofread"] = {"skipped": True, "reason": "writer_local"}
        if text and clf.get("ok"):
            rec["path"] = "local_only"
            rec["final_text"] = text
            rec["final_source"] = "local_draft"
            rec["unproofread_local_draft"] = True
            if not released:
                yield from _emit_remaining(text)
            else:
                # Flush any tail that arrived in the done payload only.
                yield from _emit_remaining(text)
        else:
            # Do not flash a policy refusal. If we already released some
            # in-character tokens, leave them (no splice). Otherwise replace
            # with a short retry line.
            rec["path"] = "local_draft_unusable"
            rec["final_source"] = "local_draft_unusable"
            rec["unproofread_local_draft"] = True
            rec["error"] = local.get("error") or "local_draft_unusable"
            if released and rec.get("streamed_text"):
                rec["final_text"] = rec["streamed_text"]
            else:
                rec["final_text"] = "呢輪寫唔成，請稍後再試。"
                rec["streamed_text"] = ""
                yield from _emit_remaining(rec["final_text"])
        return

    # --- default: Grok writes the whole turn first ---
    yield {"event": "status", "data": {"text": STATUS_GROK, "stage": "grok_write"}}
    grok_w = {}
    for ev in _call_grok_events("grok_write", system, writer_user):
        if ev.get("event") == "_grok_result":
            grok_w = ev.get("data") or {}
        else:
            yield ev
    clf = _classify(grok_w.get("text") or "")
    rec["stages"]["grok_write"] = {
        "wall_s": grok_w.get("wall_s"),
        "rc": grok_w.get("rc"),
        "ok_process": grok_w.get("ok_process"),
        "output_format": grok_w.get("output_format"),
        "classification": clf,
        "error": grok_w.get("error"),
        "source": grok_w.get("source"),
        "adjusted_flags": grok_w.get("adjusted_flags", False),
    }
    try:
        pipe.write_text(case_dir / "grok_write_text.txt", grok_w.get("text") or "")
    except Exception:
        pass

    if _usable(grok_w):
        rec["path"] = "grok_only"
        rec["final_text"] = (grok_w.get("text") or "").strip()
        rec["final_source"] = "grok_write"
        rec["stages"]["local_draft"] = {"skipped": True, "reason": "grok_ok"}
        rec["stages"]["grok_proofread"] = {"skipped": True, "reason": "grok_ok"}
        yield from _emit_remaining(rec["final_text"])
        return

    # Grok could not write a permitted turn: do not show the refusal.
    yield {"event": "status", "data": {"text": STATUS_FALLBACK, "stage": "local_draft"}}
    local = _call_local(local_system, local_user)
    draft = (local.get("text") or "").strip()
    local_clf = _classify(draft)
    rec["stages"]["local_draft"] = {
        "wall_s": local.get("wall_s"),
        "classification": local_clf,
        "error": local.get("error"),
        "source": local.get("source"),
    }
    try:
        pipe.write_text(case_dir / "local_draft.txt", draft)
    except Exception:
        pass

    if not draft or not local_clf.get("ok"):
        rec["path"] = "local_draft_unusable" if draft else "grok_refusal_local_failed"
        rec["final_text"] = "呢輪寫唔成，請稍後再試。"
        rec["final_source"] = "local_draft_unusable" if draft else "grok_write_unusable"
        rec["unproofread_local_draft"] = True
        rec["error"] = local.get("error") or rec["path"]
        rec["stages"]["grok_proofread"] = {"skipped": True, "reason": "no_local_draft"}
        yield from _emit_remaining(rec["final_text"])
        return

    # Proofread the whole local draft. Do not stream the unproofed draft
    # first, then replace it — that would splice two writers.
    yield {"event": "status", "data": {"text": STATUS_PROOF, "stage": "grok_proofread"}}
    proof_user = proof_user_fn(draft)
    grok_p = {}
    for ev in _call_grok_events("grok_proofread", proof_system, proof_user):
        if ev.get("event") == "_grok_result":
            grok_p = ev.get("data") or {}
        else:
            yield ev
    pclf = _classify(grok_p.get("text") or "")
    rec["stages"]["grok_proofread"] = {
        "wall_s": grok_p.get("wall_s"),
        "rc": grok_p.get("rc"),
        "ok_process": grok_p.get("ok_process"),
        "classification": pclf,
        "error": grok_p.get("error"),
        "source": grok_p.get("source"),
    }
    try:
        pipe.write_text(case_dir / "grok_proofread_text.txt", grok_p.get("text") or "")
    except Exception:
        pass
    proof_ok = bool(grok_p.get("ok_process") and pclf.get("ok") and (grok_p.get("text") or "").strip())
    if proof_ok:
        rec["path"] = "local_draft_then_grok_proofread"
        rec["final_text"] = (grok_p.get("text") or "").strip()
        rec["final_source"] = "grok_proofread"
        rec["proofread_refused"] = False
    else:
        rec["path"] = "local_draft_unproofread"
        rec["final_text"] = draft
        rec["final_source"] = "local_draft"
        rec["proofread_refused"] = True
        rec["unproofread_local_draft"] = True
    yield from _emit_remaining(rec["final_text"])
