#!/usr/bin/env python3
"""Auto-image enqueue keeps the previous still when the backend is down."""
from __future__ import annotations

import unittest
from pathlib import Path
from unittest import mock
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import case_engine as ce
import image_gen as img
import server


class AutoImageTests(unittest.TestCase):
    def test_default_auto_image_is_on(self) -> None:
        self.assertTrue(img.DEFAULT_SETTINGS["auto_image"])
        case = ce.load_case("sea-mist-inn")
        state = ce.new_state(case)
        self.assertTrue(state["auto_image"])

    def test_moment_still_keeps_previous_when_backend_down(self) -> None:
        case = ce.load_case("sea-mist-inn")
        state = ce.new_state(case)
        previous = {
            "ok": True,
            "status": "ready",
            "placeholder": False,
            "image_id": "act1-lounge",
            "image_url": "/api/case/stills/sea-mist-inn/act1-lounge.jpg",
            "nsfw": False,
        }
        with mock.patch.object(server.img, "backend_status", return_value={"ready": False, "reachable": False}):
            out = server.request_case_moment_still(case, state, "廳裡好靜。", previous=previous)
        self.assertTrue(out.get("kept_previous"))
        self.assertEqual(out.get("image_url"), previous["image_url"])
        self.assertIn("出圖後備暫時用唔到", out.get("message") or "")

    def test_moment_still_enqueues_when_ready(self) -> None:
        case = ce.load_case("sea-mist-inn")
        state = ce.new_state(case)
        previous = {"ok": True, "status": "ready", "image_url": "/prev.jpg", "image_id": "act1-lounge", "nsfw": False}
        queued = {"ok": True, "status": "queued", "job_id": "abc123", "placeholder": True}
        with mock.patch.object(server.img, "backend_status", return_value={"ready": True}), mock.patch.object(
            server.img, "enqueue_case_still", return_value=queued
        ) as enq:
            out = server.request_case_moment_still(case, state, "佢坐喺琴邊。", previous=previous)
        enq.assert_called_once()
        self.assertEqual(out.get("job_id"), "abc123")
        self.assertEqual(out.get("image_url"), "/prev.jpg")
        self.assertTrue(str(state.get("display_image_id") or "").startswith("moment-"))
        self.assertIn("稍後補上", out.get("message") or "")

    def test_companion_auto_still_quiet_when_unavailable(self) -> None:
        with mock.patch.object(server.img, "load_settings", return_value={"auto_image": True}), mock.patch.object(
            server.ident, "has_anchor", return_value=True
        ), mock.patch.object(server.img, "backend_status", return_value={"ready": False}):
            out = server.enqueue_companion_auto_still()
        self.assertEqual(out.get("status"), "unavailable")
        self.assertTrue(out.get("kept_previous"))
        self.assertIn("出圖後備暫時用唔到", out.get("message") or "")


if __name__ == "__main__":
    unittest.main()
