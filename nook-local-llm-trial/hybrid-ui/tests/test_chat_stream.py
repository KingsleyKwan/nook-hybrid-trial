#!/usr/bin/env python3
"""Streaming helpers: SSE formatting, writer choice, no refusal flash."""
from __future__ import annotations

import unittest
from pathlib import Path
from unittest import mock
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "hybrid"))
import chat_stream


class ChatStreamUnitTests(unittest.TestCase):
    def test_normalize_writer(self) -> None:
        self.assertEqual(chat_stream.normalize_writer("Grok"), "grok")
        self.assertEqual(chat_stream.normalize_writer("本機 7B"), "local")
        self.assertEqual(chat_stream.normalize_writer("qwen2.5-7b"), "local")

    def test_wants_sse(self) -> None:
        self.assertTrue(chat_stream.wants_sse({"Accept": "text/event-stream"}, {}))
        self.assertTrue(chat_stream.wants_sse({}, {"stream": True}))
        self.assertFalse(chat_stream.wants_sse({"Accept": "application/json"}, {}))

    def test_format_sse_and_ping(self) -> None:
        raw = chat_stream.format_sse("delta", {"text": "雨未停。"}).decode("utf-8")
        self.assertIn("event: delta", raw)
        self.assertIn('"text": "雨未停。"', raw)
        self.assertTrue(raw.endswith("\n\n"))
        self.assertEqual(chat_stream.format_sse("ping"), b": ping\n\n")

    def test_visible_preview_strips_sidecars(self) -> None:
        text = '可見對白。<nook_state>{"location":"x"}</nook_state>\n<nook_status>{"time":"夜"}</nook_status>'
        self.assertEqual(chat_stream.visible_preview(text), "可見對白。")

    def test_grok_ok_streams_only_final_usable_turn(self) -> None:
        rec = {"stages": {}}
        grok = {
            "ok_process": True,
            "text": '「我喺度。」\n<nook_state>{"mood":"平靜"}</nook_state>',
            "wall_s": 0.1,
            "source": "xai_api",
        }
        events = []
        with mock.patch.object(chat_stream.pipe, "call_grok_chat", return_value=grok):
            for ev in chat_stream.write_hybrid_turn(
                system="s",
                writer_user="u",
                local_system="s",
                local_user="u",
                proof_system="s",
                proof_user_fn=lambda d: d,
                writer="grok",
                case_dir=Path("/tmp"),
                rec=rec,
            ):
                events.append(ev)
        kinds = [e["event"] for e in events]
        self.assertIn("delta", kinds)
        self.assertNotIn("error", kinds)
        text = "".join(e["data"]["text"] for e in events if e["event"] == "delta")
        self.assertIn("我喺度", text)
        self.assertNotIn("nook_state", text)
        self.assertEqual(rec["path"], "grok_only")

    def test_grok_refusal_does_not_flash_then_uses_local(self) -> None:
        rec = {"stages": {}}
        grok = {"ok_process": True, "text": "Sorry, I cannot write that. 我不能寫呢類內容。", "wall_s": 0.1, "source": "grok_cli"}
        local = {"ok_process": True, "text": "「我斟杯熱茶畀你。」", "wall_s": 0.1, "source": "local_stream"}
        proof = {"ok_process": True, "text": "「我斟杯熱茶畀你，慢慢嚟。」", "wall_s": 0.1, "source": "grok_cli"}
        events = []
        with mock.patch.object(chat_stream.pipe, "call_grok_chat", side_effect=[grok, proof]), mock.patch.object(
            chat_stream.pipe, "ensure_local", return_value={"already_running": True}
        ), mock.patch.object(chat_stream.pipe, "call_local_stream", return_value=local):
            for ev in chat_stream.write_hybrid_turn(
                system="s",
                writer_user="u",
                local_system="s",
                local_user="u",
                proof_system="s",
                proof_user_fn=lambda d: "proof " + d,
                writer="grok",
                case_dir=Path("/tmp"),
                rec=rec,
            ):
                events.append(ev)
        text = "".join(e["data"]["text"] for e in events if e["event"] == "delta")
        self.assertNotIn("I cannot", text)
        self.assertNotIn("我不能寫呢類", text)
        self.assertIn("熱茶", text)
        self.assertEqual(rec["path"], "local_draft_then_grok_proofread")
        self.assertIn("慢慢嚟", text)

    def test_local_writer_skips_grok_write(self) -> None:
        rec = {"stages": {}}
        local = {"ok_process": True, "text": "「夜燈仲亮住。」", "wall_s": 0.05, "source": "local_stream"}
        events = []
        with mock.patch.object(chat_stream.pipe, "ensure_local", return_value={"already_running": True}), mock.patch.object(
            chat_stream.pipe, "call_local_stream", return_value=local
        ), mock.patch.object(chat_stream.pipe, "call_grok_chat") as grok:
            for ev in chat_stream.write_hybrid_turn(
                system="s",
                writer_user="u",
                local_system="s",
                local_user="u",
                proof_system="s",
                proof_user_fn=lambda d: d,
                writer="local",
                case_dir=Path("/tmp"),
                rec=rec,
            ):
                events.append(ev)
            grok.assert_not_called()
        text = "".join(e["data"]["text"] for e in events if e["event"] == "delta")
        self.assertIn("夜燈", text)
        self.assertEqual(rec["path"], "local_only")


if __name__ == "__main__":
    unittest.main()
