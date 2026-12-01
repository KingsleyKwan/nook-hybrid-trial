#!/usr/bin/env python3
"""Case-demo isolation, recap visibility, sidecar strip, and forced-off adult switch.

Uses fake PINs only. Does not read or write the real secret directory.
"""
from __future__ import annotations

import hashlib
import http.client
import importlib
import json
import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

UI = Path(__file__).resolve().parents[1]
import sys

sys.path.insert(0, str(UI))

import access_gate  # noqa: E402
import case_engine as ce  # noqa: E402
import case_play  # noqa: E402
import image_gen  # noqa: E402
import server  # noqa: E402


OWNER_PIN = "OWNER-FAKE-234"
DEMO_PIN = "DEMO-FAKE-5678"
LEAKS = (
    "程可薇暗中",
    "私下真實",
    "保持得體，唔主動招認",
    "收購海霧莊",
    "black grand piano",
    "pin_sha256",
)


def _demo_file(secret: Path) -> None:
    digest = hashlib.sha256(DEMO_PIN.encode()).hexdigest()
    payload = {
        "version": 1,
        "accounts": [
            {
                "id": "demo-01",
                "label": "示範 1",
                "pin_sha256": digest,
                "mode": "case",
                "case_id": "sea-mist-inn",
                "nsfw": False,
            },
            {
                "id": "demo-02",
                "label": "示範 2",
                "pin_sha256": hashlib.sha256(b"DEMO-FAKE-0002").hexdigest(),
                "mode": "case",
                "case_id": "sea-mist-inn",
                "nsfw": False,
            },
        ],
    }
    (secret / "demo-pins.json").write_text(json.dumps(payload), encoding="utf-8")
    (secret / "access.pin").write_text(OWNER_PIN + "\n", encoding="utf-8")


class PromptAndStillTests(unittest.TestCase):
    def test_case_system_prompt_is_the_case_not_the_companion(self) -> None:
        case = ce.load_case("sea-mist-inn")
        state = ce.new_state(case)
        state["talking_to"] = "su_qinglan"
        system = server.case_system_prompt(case, state)
        self.assertIn("唔可以承認或洩露真正兇手", system)
        self.assertNotIn("林晚晴", system)
        self.assertNotIn("頂樓 VIP", system)

    def test_case_still_prompts_stay_non_adult(self) -> None:
        positive, negative = image_gen.case_still_prompts("cliffside inn lounge at night, rain")
        self.assertIsNone(__import__("re").search(r"\bnsfw\b", positive))
        self.assertIn("nsfw", negative)
        self.assertIn("gore", negative)
        self.assertIn("original characters only", positive)


class CaseHttpTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.secret = root / "secret"
        self.secret.mkdir()
        _demo_file(self.secret)
        self.env = mock.patch.dict(os.environ, {"NOOK_HYBRID_SECRET_DIR": str(self.secret)})
        self.env.start()
        importlib.reload(access_gate)
        self.logs = root / "logs"
        self.logs.mkdir()
        self._prev = {
            "HISTORY_FILE": server.HISTORY_FILE,
            "HISTORY_ARCHIVE": server.HISTORY_ARCHIVE,
            "SCENE_STATE_FILE": server.SCENE_STATE_FILE,
            "MEMORY_FILE": server.MEMORY_FILE,
            "PUPPET_STILL_FILE": server.PUPPET_STILL_FILE,
            "LOGS": server.LOGS,
            "TURNS": server.TURNS,
            "history": server.history,
            "scene_state": server.scene_state,
            "long_term_memory": server.long_term_memory,
            "img_LOGS": image_gen.LOGS,
            "SCENE_DIR": image_gen.SCENE_DIR,
            "SETTINGS_FILE": image_gen.SETTINGS_FILE,
        }
        server.LOGS = self.logs
        server.TURNS = self.logs / "turns"
        server.HISTORY_FILE = self.logs / "history.json"
        server.HISTORY_ARCHIVE = self.logs / "history-archive"
        server.SCENE_STATE_FILE = self.logs / "scene-state.json"
        server.MEMORY_FILE = self.logs / "memory" / "lin_wanqing.json"
        server.PUPPET_STILL_FILE = self.logs / "puppet-still.json"
        server.history = [{"role": "assistant", "text": "OWNER-MARKER-LIN", "path": "grok_only"}]
        server.scene_state = {"marker": "SCENE-MARKER"}
        server.long_term_memory = {"marker": "MEMORY-MARKER"}
        image_gen.LOGS = self.logs
        image_gen.SCENE_DIR = self.logs / "scene-images"
        image_gen.SETTINGS_FILE = self.logs / "story-settings.json"
        self.owner_history = json.dumps(server.history, ensure_ascii=False).encode("utf-8")
        server.HISTORY_FILE.write_bytes(self.owner_history)
        self.scene_bytes = b'{"marker":"SCENE-MARKER"}\n'
        self.memory_bytes = b'{"marker":"MEMORY-MARKER"}\n'
        server.SCENE_STATE_FILE.write_bytes(self.scene_bytes)
        server.MEMORY_FILE.parent.mkdir(parents=True, exist_ok=True)
        server.MEMORY_FILE.write_bytes(self.memory_bytes)
        self.settings_bytes = b'{"nsfw": true, "auto_image": true, "cover": true, "style": "keep"}\n'
        image_gen.SETTINGS_FILE.write_bytes(self.settings_bytes)
        other = self.logs / "accounts" / "demo-02"
        other.mkdir(parents=True)
        self.other_history = other / "history.json"
        self.other_bytes = b'{"marker":"DEMO-02"}\n'
        self.other_history.write_bytes(self.other_bytes)
        case_play._stores.clear()
        server._still_jobs.clear()
        self.grok = mock.patch.object(server.pipe, "call_grok", side_effect=self._grok)
        self.grok_chat = mock.patch.object(server.pipe, "call_grok_chat", side_effect=self._grok)
        self.local = mock.patch.object(server.pipe, "call_local", side_effect=AssertionError("local"))
        self.ensure_local = mock.patch.object(
            server.pipe, "ensure_local", side_effect=AssertionError("ensure_local")
        )
        self.still = mock.patch.object(
            server,
            "request_case_still",
            return_value={
                "ok": True,
                "status": "placeholder",
                "placeholder": True,
                "image_url": None,
                "nsfw": False,
            },
        )
        self.puppet = mock.patch.object(server, "maybe_queue_puppet")
        self.scene_job = mock.patch.object(server.img, "start_scene_job")
        self.grok.start()
        self.grok_chat.start()
        self.local.start()
        self.ensure_local.start()
        self.still.start()
        self.puppet_mock = self.puppet.start()
        self.scene_job_mock = self.scene_job.start()
        self.captured_system = ""
        self.httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.scene_job.stop()
        self.puppet.stop()
        self.still.stop()
        self.local.stop()
        self.ensure_local.stop()
        self.grok_chat.stop()
        self.grok.stop()
        server.HISTORY_FILE = self._prev["HISTORY_FILE"]
        server.HISTORY_ARCHIVE = self._prev["HISTORY_ARCHIVE"]
        server.SCENE_STATE_FILE = self._prev["SCENE_STATE_FILE"]
        server.MEMORY_FILE = self._prev["MEMORY_FILE"]
        server.PUPPET_STILL_FILE = self._prev["PUPPET_STILL_FILE"]
        server.LOGS = self._prev["LOGS"]
        server.TURNS = self._prev["TURNS"]
        server.history = self._prev["history"]
        server.scene_state = self._prev["scene_state"]
        server.long_term_memory = self._prev["long_term_memory"]
        image_gen.LOGS = self._prev["img_LOGS"]
        image_gen.SCENE_DIR = self._prev["SCENE_DIR"]
        image_gen.SETTINGS_FILE = self._prev["SETTINGS_FILE"]
        self.env.stop()
        importlib.reload(access_gate)
        case_play._stores.clear()
        self.tmp.cleanup()

    def _grok(self, system, user, artifact_dir, tag, timeout_s=240):
        self.captured_system = system
        return {
            "ok_process": True,
            "text": (
                "「茶涼咗，唔似啱啱倒。」\n"
                '<nook_case>{"discover":["cold_tea"],"branch":"letter"}</nook_case>\n'
                '<nook_state>{"affection": 80}</nook_state>'
            ),
            "rc": 0,
            "wall_s": 0.01,
            "output_format": "text",
            "error": None,
            "adjusted_flags": False,
        }

    def _req(self, method: str, path: str, body: bytes | None = None, headers: dict | None = None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
        conn.request(method, path, body=body, headers=headers or {})
        resp = conn.getresponse()
        raw = resp.read()
        status = resp.status
        hdrs = resp.getheaders()
        conn.close()
        return status, hdrs, raw

    def _cookie_from(self, hdrs) -> str:
        for key, value in hdrs:
            if key.lower() == "set-cookie":
                return value.split(";", 1)[0]
        return ""

    def _login(self, pin: str) -> str:
        status, hdrs, raw = self._req(
            "POST",
            "/api/login",
            json.dumps({"pin": pin}).encode(),
            {"Content-Type": "application/json", "CF-Connecting-IP": "203.0.113.10"},
        )
        self.assertEqual(status, 200)
        text = raw.decode("utf-8")
        self.assertNotIn(pin, text)
        data = json.loads(text)
        self.assertEqual(data["mode"], "case")
        self.assertEqual(data["account_id"], "demo-01")
        self.assertNotIn("pin_sha256", data)
        cookie = self._cookie_from(hdrs)
        self.assertTrue(cookie.startswith("nook_trial_session="))
        return cookie

    def _demo_headers(self, cookie: str, extra: dict | None = None) -> dict:
        headers = {
            "Cookie": cookie,
            "CF-Connecting-IP": "203.0.113.10",
            "Content-Type": "application/json",
        }
        if extra:
            headers.update(extra)
        return headers

    def _assert_owner_untouched(self) -> None:
        self.assertEqual(server.HISTORY_FILE.read_bytes(), self.owner_history)
        self.assertEqual(server.SCENE_STATE_FILE.read_bytes(), self.scene_bytes)
        self.assertEqual(server.MEMORY_FILE.read_bytes(), self.memory_bytes)
        self.assertEqual(self.other_history.read_bytes(), self.other_bytes)
        self.assertEqual(server.history, [{"role": "assistant", "text": "OWNER-MARKER-LIN", "path": "grok_only"}])
        self.assertEqual(image_gen.SETTINGS_FILE.read_bytes(), self.settings_bytes)

    def test_login_routes_and_unknown_session(self) -> None:
        cookie = self._login(DEMO_PIN)
        status, hdrs, raw = self._req("GET", "/", headers=self._demo_headers(cookie))
        self.assertEqual(status, 302)
        self.assertEqual(dict(hdrs).get("Location") or dict((k, v) for k, v in hdrs)["Location"], "/case")
        status, hdrs, raw = self._req("GET", "/case", headers=self._demo_headers(cookie))
        self.assertEqual(status, 200)
        page = raw.decode("utf-8")
        self.assertIn("提出推論", page)
        self.assertIn("劇情回顧", page)
        self.assertIn("開新對話", page)
        self.assertIn("顯示更多", page)
        self.assertNotIn("呢個場面", page)
        self.assertNotIn("nsfw", page.lower())

        status, hdrs, _raw = self._req("GET", "/case")
        self.assertEqual(status, 302)
        location = dict(hdrs)["Location"]
        self.assertEqual(location, "/")

        token = access_gate.issue_session("demo-99")
        headers = self._demo_headers(f"nook_trial_session={token}")
        status, _hdrs, raw = self._req("GET", "/api/status", headers=headers)
        self.assertEqual(status, 401)
        self.assertNotIn("OWNER-MARKER-LIN", raw.decode("utf-8"))
        self._assert_owner_untouched()

        index = (UI / "static" / "index.html").read_text(encoding="utf-8")
        for token_s in (
            "prose-nar",
            "prose-thought",
            "prose-act",
            "prose-say",
            "function renderBody",
            "puppet-stage",
            "setPuppetImage",
        ):
            self.assertIn(token_s, index)
        self.assertIn('data.mode === "case"', index)
        login = (UI / "static" / "login.html").read_text(encoding="utf-8")
        self.assertIn('data.mode === "case"', login)

    def test_chat_isolates_strips_sidecar_and_blocks_adult_switch(self) -> None:
        cookie = self._login(DEMO_PIN)
        headers = self._demo_headers(cookie)
        status, _hdrs, raw = self._req(
            "POST",
            "/api/chat",
            json.dumps({"message": "練習室嗰杯茶點解涼咗？"}).encode(),
            headers,
        )
        self.assertEqual(status, 200, raw.decode("utf-8", errors="replace")[:500])
        data = json.loads(raw.decode("utf-8"))
        self.assertTrue(data["ok"])
        self.assertEqual(data["mode"], "case")
        self.assertIs(data["nsfw"], False)
        self.assertIn("茶涼咗", data["text"])
        self.assertNotIn("nook_case", data["text"])
        self.assertNotIn("nook_state", data["text"])
        self.assertNotIn("affection", data["text"])
        clue_ids = [c["id"] for c in data["case_state"]["clues"]]
        self.assertIn("cold_tea", clue_ids)
        self.assertIn("rejected_score", clue_ids)
        self.assertIn("letter", [b["id"] for b in data["case_state"]["branches"]])
        self.assertIs(data["case_state"]["nsfw"], False)
        self.assertNotIn("puppet", data)
        self.puppet_mock.assert_not_called()
        self.scene_job_mock.assert_not_called()
        self.assertIn("唔可以承認或洩露真正兇手", self.captured_system)
        self.assertNotIn("林晚晴", self.captured_system)
        demo_history = (self.logs / "accounts" / "demo-01" / "history.json").read_text(encoding="utf-8")
        self.assertNotIn("nook_case", demo_history)
        self.assertNotIn("affection", demo_history)
        self.assertNotIn("OWNER-MARKER-LIN", demo_history)
        state = json.loads((self.logs / "accounts" / "demo-01" / "case-state.json").read_text(encoding="utf-8"))
        self.assertIs(state["nsfw"], False)
        self._assert_owner_untouched()

        status, _hdrs, raw = self._req(
            "POST",
            "/api/settings",
            json.dumps({"nsfw": True, "auto_image": True}).encode(),
            headers,
        )
        self.assertEqual(status, 200)
        body = json.loads(raw.decode("utf-8"))
        self.assertIs(body["nsfw"], False)
        self.assertIs(body["auto_image"], False)
        self.assertEqual(image_gen.SETTINGS_FILE.read_bytes(), self.settings_bytes)
        self._assert_owner_untouched()

    def test_recap_hidden_until_accusation(self) -> None:
        cookie = self._login(DEMO_PIN)
        headers = self._demo_headers(cookie)
        case = ce.load_case("sea-mist-inn")
        state = ce.new_state(case)
        state["act_id"] = "act4"
        state["act_index"] = 4
        state["act_entered_at"] = time.time()
        state["user_turns_in_act"] = 0
        account_dir = self.logs / "accounts" / "demo-01"
        account_dir.mkdir(parents=True)
        (account_dir / "case-state.json").write_text(
            json.dumps(state, ensure_ascii=False),
            encoding="utf-8",
        )
        case_play._stores.clear()

        status, _hdrs, raw = self._req("GET", "/api/case/recap", headers=headers)
        self.assertEqual(status, 403)
        text = raw.decode("utf-8")
        for leak in LEAKS:
            self.assertNotIn(leak, text)
        status, _hdrs, raw = self._req("GET", "/api/case", headers=headers)
        self.assertEqual(status, 200)
        public = raw.decode("utf-8")
        for leak in LEAKS:
            self.assertNotIn(leak, public)
        self.assertNotIn("recap", public)

        explanation = "佢用茶同安眠藥水令人困倦，再經閣樓入去，用窗簾銅杆佈置成意外，因為有人想收購。"
        status, _hdrs, raw = self._req(
            "POST",
            "/api/case/accuse",
            json.dumps({"culprit_id": "cheng_kewei", "explanation": explanation}).encode(),
            headers,
        )
        self.assertEqual(status, 200, raw.decode("utf-8", errors="replace")[:400])
        accused = json.loads(raw.decode("utf-8"))
        self.assertTrue(accused["cleared"])
        self.assertIs(accused["nsfw"], False)
        status, _hdrs, raw = self._req("GET", "/api/case/recap", headers=headers)
        self.assertEqual(status, 200)
        recap = json.loads(raw.decode("utf-8"))
        self.assertTrue(recap["ok"])
        self.assertIn("程可薇", recap["culprit"])
        self.assertIn("爆機", recap["intro"])
        self._assert_owner_untouched()


if __name__ == "__main__":
    unittest.main()
