#!/usr/bin/env python3
"""Tests for unified multi-mode hub, story choices, act-gated puzzle inspection,
and non-blocking simultaneous text + image UI."""
from __future__ import annotations

import hashlib
import http.client
import importlib
import json
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

UI = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(UI))

import access_gate  # noqa: E402
import case_engine as ce  # noqa: E402
import case_play  # noqa: E402
import image_gen  # noqa: E402
import server  # noqa: E402


OWNER_PIN = "OWNER-FAKE-888"
DEMO_PIN = "DEMO-FAKE-999"


class CaseInspectionEngineTests(unittest.TestCase):
    def test_inspections_are_act_gated_and_unlock_clues(self) -> None:
        case = ce.load_case("sea-mist-inn")
        state = ce.new_state(case)

        spots_act1 = ce.available_inspections(case, state)
        ids_act1 = {s["id"] for s in spots_act1}
        self.assertIn("spot_cold_tea", ids_act1)
        self.assertNotIn("spot_attic_hatch", ids_act1)
        self.assertNotIn("spot_sale_draft", ids_act1)

        # Future-act spot is blocked in Act 1.
        denied = ce.inspect_spot(case, state, "spot_attic_hatch")
        self.assertFalse(denied["ok"])

        # Act 1 spot succeeds, unlocks clue, and updates location ledger.
        res = ce.inspect_spot(case, state, "spot_cold_tea")
        self.assertTrue(res["ok"])
        self.assertEqual([c["id"] for c in res["discovered"]], ["cold_tea"])
        self.assertIn("cold_tea", state["clues"])
        self.assertIn("spot_cold_tea", state["inspected"])
        pub = ce.public_state(case, state)
        self.assertEqual(pub["total_clues"], 10)
        self.assertEqual(pub["acts_total"], 5)
        tea_spot = next(s for s in pub["inspections"] if s["id"] == "spot_cold_tea")
        self.assertTrue(tea_spot["inspected"])

        # Re-inspecting does not duplicate clue discovery.
        again = ce.inspect_spot(case, state, "spot_cold_tea")
        self.assertTrue(again["ok"])
        self.assertTrue(again["already_inspected"])
        self.assertEqual(again["discovered"], [])


class StoryChoicesParserTests(unittest.TestCase):
    def test_strip_story_choices_removes_tag_and_returns_list(self) -> None:
        raw = '「仲未瞓？」\n<nook_choices>["行去窗邊","問佢攰唔攰","斟杯暖水"]</nook_choices>'
        visible, choices = server.strip_story_choices(raw)
        self.assertEqual(visible, "「仲未瞓？」")
        self.assertEqual(choices, ["行去窗邊", "問佢攰唔攰", "斟杯暖水"])
        self.assertNotIn("nook_choices", visible)


class MultiModeHttpTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.secret = root / "secret"
        self.secret.mkdir()
        (self.secret / "access.pin").write_text(OWNER_PIN + "\n", encoding="utf-8")
        demo_payload = {
            "version": 1,
            "accounts": [
                {
                    "id": "demo-01",
                    "label": "示範 1",
                    "pin_sha256": hashlib.sha256(DEMO_PIN.encode()).hexdigest(),
                    "mode": "case",
                    "case_id": "sea-mist-inn",
                    "nsfw": False,
                }
            ],
        }
        (self.secret / "demo-pins.json").write_text(json.dumps(demo_payload), encoding="utf-8")
        self.env = mock.patch.dict(os.environ, {"NOOK_HYBRID_SECRET_DIR": str(self.secret)})
        self.env.start()
        importlib.reload(access_gate)

        self.logs = root / "logs"
        self.logs.mkdir()
        self._prev = {
            "LOGS": server.LOGS,
            "TURNS": server.TURNS,
            "HISTORY_FILE": server.HISTORY_FILE,
            "SCENE_STATE_FILE": server.SCENE_STATE_FILE,
            "MEMORY_FILE": server.MEMORY_FILE,
            "history": server.history,
            "img_LOGS": image_gen.LOGS,
            "SETTINGS_FILE": image_gen.SETTINGS_FILE,
        }
        server.LOGS = self.logs
        server.TURNS = self.logs / "turns"
        server.HISTORY_FILE = self.logs / "history.json"
        server.SCENE_STATE_FILE = self.logs / "scene-state.json"
        server.MEMORY_FILE = self.logs / "memory" / "lin_wanqing.json"
        server.history = [{"role": "assistant", "text": "OWNER-COMPANION-ONLY", "path": "grok_only"}]
        self.owner_hist_bytes = json.dumps(server.history, ensure_ascii=False).encode("utf-8")
        server.HISTORY_FILE.write_bytes(self.owner_hist_bytes)
        image_gen.LOGS = self.logs
        image_gen.SETTINGS_FILE = self.logs / "story-settings.json"
        case_play._stores.clear()
        self.still = mock.patch.object(
            server,
            "request_case_still",
            return_value={"ok": True, "status": "placeholder", "placeholder": True, "image_url": None, "nsfw": False},
        )
        self.still.start()
        self.httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.still.stop()
        for k, v in self._prev.items():
            if k == "img_LOGS":
                image_gen.LOGS = v
            elif k == "SETTINGS_FILE":
                image_gen.SETTINGS_FILE = v
            else:
                setattr(server, k, v)
        self.env.stop()
        importlib.reload(access_gate)
        case_play._stores.clear()
        self.tmp.cleanup()

    def _req(self, method: str, path: str, body: dict | None = None, headers: dict | None = None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
        raw_body = json.dumps(body).encode("utf-8") if body is not None else None
        hdrs = dict(headers or {})
        if raw_body is not None:
            hdrs.setdefault("Content-Type", "application/json")
        conn.request(method, path, body=raw_body, headers=hdrs)
        resp = conn.getresponse()
        data = resp.read()
        resp_hdrs = resp.getheaders()
        status = resp.status
        conn.close()
        return status, resp_hdrs, data

    def test_owner_can_switch_modes_and_inspect_case_without_touching_companion(self) -> None:
        # Owner switches to story mode
        st, hdrs, raw = self._req("POST", "/api/mode", {"mode": "story"})
        self.assertEqual(st, 200)
        body = json.loads(raw.decode("utf-8"))
        self.assertEqual(body["play_style"], "story")
        self.assertEqual(body["redirect"], "/")
        cookie = dict(hdrs).get("Set-Cookie", "").split(";", 1)[0]
        self.assertEqual(cookie, "nook_owner_mode=story")

        st, _h, raw = self._req("GET", "/api/status", headers={"Cookie": cookie})
        self.assertEqual(st, 200)
        status_data = json.loads(raw.decode("utf-8"))
        self.assertEqual(status_data["play_style"], "story")
        self.assertTrue(status_data["can_switch_mode"])

        # Owner switches to case mode (isolated under owner-case)
        st, hdrs, raw = self._req("POST", "/api/mode", {"mode": "case"})
        self.assertEqual(st, 200)
        case_cookie = dict(hdrs).get("Set-Cookie", "").split(";", 1)[0]
        self.assertEqual(case_cookie, "nook_owner_mode=case")

        st, _h, raw = self._req("GET", "/case", headers={"Cookie": case_cookie})
        self.assertEqual(st, 200)
        self.assertIn("搜查現場", raw.decode("utf-8"))

        st, _h, raw = self._req("POST", "/api/case/inspect", {"spot_id": "spot_cold_tea"}, headers={"Cookie": case_cookie})
        self.assertEqual(st, 200)
        insp = json.loads(raw.decode("utf-8"))
        self.assertTrue(insp["ok"])
        self.assertEqual(insp["discovered"][0]["id"], "cold_tea")
        self.assertTrue(insp["state"].get("can_switch_mode"))
        # Owner companion history stays untouched
        self.assertEqual(server.HISTORY_FILE.read_bytes(), self.owner_hist_bytes)

    def test_demo_pin_cannot_switch_mode(self) -> None:
        st, hdrs, _raw = self._req(
            "POST",
            "/api/login",
            {"pin": DEMO_PIN},
            headers={"CF-Connecting-IP": "203.0.113.20"},
        )
        self.assertEqual(st, 200)
        session_cookie = dict(hdrs).get("Set-Cookie", "").split(";", 1)[0]
        st, _h, raw = self._req(
            "POST",
            "/api/mode",
            {"mode": "companion"},
            headers={"Cookie": session_cookie, "CF-Connecting-IP": "203.0.113.20"},
        )
        self.assertEqual(st, 403)
        self.assertFalse(json.loads(raw.decode("utf-8"))["ok"])


class MultiModeUiContractTests(unittest.TestCase):
    def test_index_has_mode_hub_story_bar_and_nonblocking_auto_image(self) -> None:
        index = (UI / "static" / "index.html").read_text(encoding="utf-8")
        self.assertIn('id="mode-hub"', index)
        self.assertIn('id="story-bar"', index)
        self.assertIn('id="live-draw-pill"', index)
        self.assertIn("makeSceneLoadingCard", index)
        self.assertIn("if (!silent) busy = true;", index)
        self.assertIn("nook_choices", index)

    def test_case_has_inspect_bar_toast_deduce_hints_and_no_forbidden_copy(self) -> None:
        case_html = (UI / "static" / "case.html").read_text(encoding="utf-8")
        self.assertIn('id="inspect-bar"', case_html)
        self.assertIn('id="clue-toast"', case_html)
        self.assertIn('id="deduce-hints"', case_html)
        self.assertIn("/api/case/inspect", case_html)
        self.assertNotIn("呢個場面", case_html)
        self.assertNotIn("nsfw", case_html.lower())


if __name__ == "__main__":
    unittest.main()
