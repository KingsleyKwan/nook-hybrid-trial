#!/usr/bin/env python3
"""Unit tests for hidden scene state and dialogue-naturalness helpers. No pod."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

UI = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(UI))

import scene_state as ss  # noqa: E402
import identity  # noqa: E402
import image_gen  # noqa: E402
import server  # noqa: E402
import long_term_memory as ltm  # noqa: E402
import prose_markup as pm  # noqa: E402


GOOD_BATHROOM = (
    "我先托住你無受傷嗰邊手臂，等你坐穩先至出力。「得，慢慢嚟，重心交俾我。」"
    "你站起嗰陣我側身擋住床沿，等你站定，先一步一步橫過安靜嘅病房。"
    "到套房洗手間門口，我用腳尖輕輕推開半掩嘅門，扶你靠好洗手盆旁邊嗰條扶手，先鬆半隻手。"
    "「到喇。我喺門外等你；如果你唔穩，出聲我就入嚟。」"
)
BAD_BATHROOM = "得，我扶你。想我點，你話我知。"
BATHROOM_ASK = "我想去廁所 ⋯可唔可以扶我過去⋯唔該"


class _TmpDirs(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        root = Path(self._tmp.name)
        self.logs = root / "logs"
        self.archive = self.logs / "history-archive"
        self.logs.mkdir(parents=True)
        self._prev = {
            "HISTORY_FILE": server.HISTORY_FILE,
            "HISTORY_ARCHIVE": server.HISTORY_ARCHIVE,
            "SCENE_STATE_FILE": server.SCENE_STATE_FILE,
            "MEMORY_FILE": server.MEMORY_FILE,
            "PUPPET_STILL_FILE": server.PUPPET_STILL_FILE,
            "LOGS": server.LOGS,
            "history": list(server.history),
            "scene_state": dict(server.scene_state),
            "long_term_memory": dict(server.long_term_memory or {}),
            "IDENT_ROOT": identity.IDENT_ROOT,
            "img_LOGS": image_gen.LOGS,
            "SCENE_DIR": image_gen.SCENE_DIR,
            "SETTINGS_FILE": image_gen.SETTINGS_FILE,
        }
        server.HISTORY_FILE = self.logs / "history.json"
        server.HISTORY_ARCHIVE = self.archive
        server.SCENE_STATE_FILE = self.logs / "scene-state.json"
        server.MEMORY_FILE = self.logs / "memory" / "lin_wanqing.json"
        server.PUPPET_STILL_FILE = self.logs / "puppet-still.json"
        server.LOGS = self.logs
        server.history = []
        server.long_term_memory = ltm.default_memory()
        identity.IDENT_ROOT = root / "identity"
        identity.IDENT_ROOT.mkdir(parents=True)
        image_gen.LOGS = self.logs
        image_gen.SCENE_DIR = self.logs / "scene-images"
        image_gen.SETTINGS_FILE = self.logs / "story-settings.json"
        server.scene_state = ss.default_state(
            look=identity.load_look(), band="大人", age=28, nsfw_on=True
        )
        if not server.CHARACTER_BRIEF:
            server.load_prompts()

    def tearDown(self) -> None:
        server.HISTORY_FILE = self._prev["HISTORY_FILE"]
        server.HISTORY_ARCHIVE = self._prev["HISTORY_ARCHIVE"]
        server.SCENE_STATE_FILE = self._prev["SCENE_STATE_FILE"]
        server.MEMORY_FILE = self._prev["MEMORY_FILE"]
        server.PUPPET_STILL_FILE = self._prev["PUPPET_STILL_FILE"]
        server.LOGS = self._prev["LOGS"]
        server.history = self._prev["history"]
        server.scene_state = self._prev["scene_state"]
        server.long_term_memory = self._prev["long_term_memory"]
        identity.IDENT_ROOT = self._prev["IDENT_ROOT"]
        image_gen.LOGS = self._prev["img_LOGS"]
        image_gen.SCENE_DIR = self._prev["SCENE_DIR"]
        image_gen.SETTINGS_FILE = self._prev["SETTINGS_FILE"]
        self._tmp.cleanup()


class SidecarStripTests(unittest.TestCase):
    def test_strips_valid_sidecar(self) -> None:
        raw = "今晚好靜。\n<nook_state>{\"location\": \"套房洗手間\", \"affection\": 40}</nook_state>\n"
        visible, delta = ss.strip_state_sidecar(raw)
        self.assertEqual(visible, "今晚好靜。")
        self.assertEqual(delta["location"], "套房洗手間")
        self.assertEqual(delta["affection"], 40)
        self.assertNotIn("nook_state", visible)
        self.assertNotIn("affection", visible)

    def test_parse_failure_hides_raw_json_and_keeps_no_delta(self) -> None:
        raw = "我扶住你。\n<nook_state>{this is not json}</nook_state>"
        visible, delta = ss.strip_state_sidecar(raw)
        self.assertEqual(visible, "我扶住你。")
        self.assertIsNone(delta)
        self.assertNotIn("{", visible)
        self.assertNotIn("nook_state", visible.lower())

    def test_unclosed_fence_is_stripped(self) -> None:
        raw = "到喇。\n<nook_state>\n{\"location\": \"套房洗手間\"}"
        visible, delta = ss.strip_state_sidecar(raw)
        self.assertEqual(visible, "到喇。")
        self.assertEqual(delta["location"], "套房洗手間")
        self.assertNotIn("location", visible)

    def test_trailing_bare_json_with_starter_keys_is_stripped(self) -> None:
        raw = "慢慢行就得。\n{\"affection\": 36, \"mood\": \"溫柔\"}"
        visible, delta = ss.strip_state_sidecar(raw)
        self.assertEqual(visible, "慢慢行就得。")
        self.assertEqual(delta["affection"], 36)
        self.assertNotIn("affection", visible)


class ClampAndSchemaTests(unittest.TestCase):
    def _base(self, **kw) -> dict:
        return ss.default_state(band="大人", age=28, nsfw_on=True, **kw)

    def test_clamps_meters_and_delta(self) -> None:
        prev = self._base()
        prev["affection"] = 32
        merged = ss.merge_and_clamp(
            prev,
            {"affection": 90, "embarrassment": -10, "trust": 80, "fatigue": 10},
            band="大人",
            age=28,
            nsfw_on=True,
        )
        self.assertEqual(merged["affection"], 40)  # 32 + 8
        self.assertEqual(merged["embarrassment"], 20)  # 28 - 8, not below via -10 from 28? wait default 28, -10 would be 18 then clamp delta to 20
        self.assertNotIn("trust", merged)
        self.assertNotIn("fatigue", merged)
        self.assertEqual(merged["affection"], min(32 + ss.MAX_DELTA, 90))

    def test_major_event_allows_larger_swing_but_stays_0_100(self) -> None:
        prev = self._base()
        prev["affection"] = 32
        merged = ss.merge_and_clamp(
            prev,
            {"affection": 200, "major_event": True},
            band="大人",
            age=28,
            nsfw_on=True,
        )
        self.assertEqual(merged["affection"], 100)
        self.assertNotIn("major_event", merged)

    def test_unknown_keys_rejected(self) -> None:
        merged = ss.merge_and_clamp(
            self._base(),
            {"private_intent": "想攬佢", "long_term_facts": ["喜歡紅茶"]},
            band="大人",
            age=28,
            nsfw_on=True,
        )
        self.assertNotIn("private_intent", merged)
        self.assertNotIn("long_term_facts", merged)

    def test_kids_and_teens_cannot_store_arousal(self) -> None:
        for band, age in (("小朋友", 10), ("青少年", 16)):
            prev = ss.default_state(band=band, age=age, nsfw_on=True)
            self.assertNotIn("arousal", prev)
            merged = ss.merge_and_clamp(
                prev,
                {"arousal": 80, "affection": 40},
                band=band,
                age=age,
                nsfw_on=True,
            )
            self.assertNotIn("arousal", merged)
            prompt = ss.format_state_for_prompt(merged, band=band, age=age, nsfw_on=True)
            self.assertNotIn("興奮", prompt)
            self.assertNotIn("arousal", prompt)

    def test_adult_nsfw_off_cannot_store_arousal(self) -> None:
        prev = ss.default_state(band="大人", age=28, nsfw_on=False)
        self.assertNotIn("arousal", prev)
        merged = ss.merge_and_clamp(
            prev, {"arousal": 55}, band="大人", age=28, nsfw_on=False
        )
        self.assertNotIn("arousal", merged)

    def test_adult_nsfw_on_can_store_arousal(self) -> None:
        prev = ss.default_state(band="大人", age=28, nsfw_on=True)
        self.assertIn("arousal", prev)
        merged = ss.merge_and_clamp(
            prev, {"arousal": prev["arousal"] + 5}, band="大人", age=28, nsfw_on=True
        )
        self.assertEqual(merged["arousal"], prev["arousal"] + 5)

    def test_rule_overlay_sets_ensuite_on_arrival(self) -> None:
        prev = self._base()
        prev["unfinished_beat"] = "扶去廁所，尚未到達"
        out = ss.apply_rule_overlay(prev, GOOD_BATHROOM, BATHROOM_ASK)
        self.assertEqual(out["location"], "套房洗手間")
        self.assertEqual(out["unfinished_beat"], "")


class ResetArchiveTests(_TmpDirs):
    def test_reset_archives_state_and_does_not_leak_old_affection(self) -> None:
        server.scene_state["affection"] = 88
        server.scene_state["location"] = "套房洗手間"
        ss.save_state_file(server.SCENE_STATE_FILE, server.scene_state)
        server.history = [
            {"role": "user", "text": "早安"},
            {"role": "assistant", "text": "早。"},
        ]
        server.save_history()
        stamp = server.archive_and_reset_session()
        server.history.clear()
        server.save_history()
        archived = server.HISTORY_ARCHIVE / f"scene-state-{stamp}.json"
        self.assertTrue(archived.is_file(), archived)
        saved_old = json.loads(archived.read_text(encoding="utf-8"))
        self.assertEqual(saved_old["affection"], 88)
        self.assertEqual(saved_old["location"], "套房洗手間")
        self.assertEqual(server.scene_state["affection"], ss.DEFAULT_AFFECTION)
        self.assertEqual(server.scene_state["location"], ss.DEFAULT_LOCATION)
        reloaded = ss.load_state_file(
            server.SCENE_STATE_FILE, band="大人", age=28, nsfw_on=True
        )
        self.assertEqual(reloaded["affection"], ss.DEFAULT_AFFECTION)
        self.assertEqual(reloaded["location"], ss.DEFAULT_LOCATION)


class PromptPrivacyAndHistoryTests(_TmpDirs):
    def test_writer_prompt_has_private_state_public_history_does_not(self) -> None:
        leaked = (
            "（我企喺床側。）你小心啲。\n"
            '<nook_state>{"affection": 44, "location": "醫院頂樓 VIP 病房"}</nook_state>'
        )
        server.history = [
            {"role": "user", "text": "早，晚晴。"},
            {"role": "assistant", "text": leaked},
        ]
        server.scene_state["affection"] = 44
        prompt = server.build_writer_user("可唔可以扶我去廁所", server.history)
        self.assertIn("SCENE_STATE", prompt)
        self.assertIn("private context", prompt)
        self.assertIn("do not speak", prompt)
        self.assertIn("好感 44", prompt)
        self.assertIn("位置：", prompt)
        # Public bubble / history API must not expose the sidecar or the private block.
        pub = server.public_history()
        texts = "\n".join(m.get("text") or "" for m in pub["messages"])
        self.assertNotIn("<nook_state>", texts)
        self.assertNotIn("affection", texts)
        self.assertNotIn("SCENE_STATE", texts)
        self.assertNotIn("好感 44", texts)
        self.assertIn("你小心啲。", texts)
        # Formatted model history (the transcript section) is also clean.
        formatted = server.format_history(server.history)
        self.assertNotIn("<nook_state>", formatted)
        self.assertNotIn("affection", formatted)
        self.assertIn("你小心啲。", formatted)

    def test_format_history_does_not_drop_to_four_exchanges(self) -> None:
        hist = []
        for i in range(16):
            hist.append({"role": "user", "text": f"玩家第{i}句，這是標記 MARK-{i}"})
            hist.append({"role": "assistant", "text": f"回覆第{i}句。"})
        formatted = server.format_history(hist)
        # All 16 exchanges are short, so the first marker must still be present
        # (old HISTORY_LIMIT = 8 messages would have dropped MARK-0).
        self.assertIn("MARK-0", formatted)
        self.assertIn("MARK-15", formatted)
        self.assertGreaterEqual(formatted.count("玩家："), 16)

    def test_long_history_keeps_recent_full_and_summarises_older(self) -> None:
        hist = []
        for i in range(40):
            blob = f"舊段 MARK-{i} " + ("很長的前文，用來塞滿模型提示。" * 80)
            hist.append({"role": "user", "text": blob})
            hist.append({"role": "assistant", "text": "收到。" + ("嗯，我喺度。" * 30)})
        formatted = server.format_history(hist)
        self.assertIn("較早對白撮要", formatted)
        self.assertIn("MARK-39", formatted)
        self.assertLessEqual(len(formatted), server.HISTORY_CHAR_BUDGET + 500)


class BathroomFixtureTests(unittest.TestCase):
    def test_good_fixture_arrives(self) -> None:
        self.assertTrue(ss.bathroom_progress_ok(GOOD_BATHROOM))

    def test_bad_agree_only_fails(self) -> None:
        self.assertFalse(ss.bathroom_progress_ok(BAD_BATHROOM))
        self.assertFalse(ss.bathroom_progress_ok("得，我扶你。"))

    def test_few_shot_file_matches_fixture_expectations(self) -> None:
        path = UI.parent / "hybrid" / "prompts" / "few_shots.txt"
        text = path.read_text(encoding="utf-8")
        # Split on labelled examples.
        self.assertIn("例一（好", text)
        self.assertIn("例二（壞", text)
        good = text.split("例一（好", 1)[1].split("例二（壞", 1)[0]
        bad = text.split("例二（壞", 1)[1].split("例三", 1)[0]
        self.assertTrue(ss.bathroom_progress_ok(good), good)
        self.assertFalse(ss.bathroom_progress_ok(bad), bad)

    def test_sidecar_does_not_fool_the_fixture(self) -> None:
        raw = BAD_BATHROOM + '\n<nook_state>{"location": "套房洗手間"}</nook_state>'
        self.assertFalse(ss.bathroom_progress_ok(raw))


class ImageStatePreferenceTests(_TmpDirs):
    def test_extract_beat_prefers_ensuite_from_state(self) -> None:
        look = identity.load_look()
        state = ss.default_state(look=look, band="大人", age=28, nsfw_on=True)
        state["location"] = "套房洗手間"
        state["pose_action"] = "在洗手間門口扶持"
        beat = image_gen.extract_beat(
            mode="scene",
            hint="",
            recent_visual_text="企喺窗邊望住夜景，手端住熱茶",
            last=None,
            look=look,
            style="柔光細緻動漫",
            nsfw=False,
            cover=True,
            scene_state=state,
        )
        self.assertIn("ensuite", (beat.get("scene") or "").lower())
        self.assertNotIn("window", (beat.get("pose") or "").lower())
        pos, _, _ = image_gen.beat_to_prompts(look, beat)
        self.assertFalse(image_gen.contains_cjk(pos))
        self.assertIn("ensuite", pos.lower())
        # Must not dump a long chat line into the prompt.
        self.assertFalse(
            image_gen.prompt_contains_chat_dump(
                pos,
                [{"role": "user", "text": "企喺窗邊望住夜景，手端住熱茶再講兩句醫院樓下花園嗰棵舊樹。"}],
            )
        )


class LongTermMemoryTests(_TmpDirs):
    def test_memory_survives_reset_while_scene_state_archives(self) -> None:
        server.scene_state["location"] = "套房洗手間"
        server.scene_state["pose_action"] = "在洗手間門口扶持"
        server.scene_state["affection"] = 88
        server.scene_state["relationship_stage"] = "trusted"
        ss.save_state_file(server.SCENE_STATE_FILE, server.scene_state)
        server.long_term_memory = ltm.merge_memory(
            server.long_term_memory,
            {
                "add": [{"text": "偏愛溫水，唔要剛滾", "kind": "preference"}],
                "relationship_stage": "trusted",
            },
            scene_state=server.scene_state,
            band="大人",
            age=28,
            nsfw_on=True,
        )
        server.save_long_term_memory()
        server.history = [
            {"role": "user", "text": "我鍾意溫水。"},
            {"role": "assistant", "text": "得，我記住。"},
        ]
        server.save_history()
        stamp = server.archive_and_reset_session()
        server.history.clear()
        server.save_history()
        archived = server.HISTORY_ARCHIVE / f"scene-state-{stamp}.json"
        self.assertTrue(archived.is_file())
        saved_old = json.loads(archived.read_text(encoding="utf-8"))
        self.assertEqual(saved_old["location"], "套房洗手間")
        self.assertEqual(saved_old["affection"], 88)
        self.assertEqual(server.scene_state["location"], ss.DEFAULT_LOCATION)
        self.assertEqual(server.scene_state["pose_action"], ss.DEFAULT_POSE)
        self.assertEqual(server.scene_state["affection"], ss.DEFAULT_AFFECTION)
        # Durable relationship stage is restored; memory file is not archived away.
        self.assertEqual(server.scene_state["relationship_stage"], "trusted")
        self.assertTrue(server.MEMORY_FILE.is_file())
        reloaded = ltm.load_memory_file(server.MEMORY_FILE, band="大人", age=28, nsfw_on=True)
        texts = [f["text"] for f in reloaded["facts"]]
        self.assertTrue(any("溫水" in item for item in texts), texts)
        self.assertEqual(reloaded["relationship_stage"], "trusted")
        self.assertFalse((server.HISTORY_ARCHIVE / f"memory-{stamp}.json").exists())

    def test_memory_and_state_sidecars_never_appear_in_public_history(self) -> None:
        raw = (
            "{act}我把溫水杯放到床几。{/act}「記住喇。」\n"
            '<nook_state>{"affection": 40, "location": "醫院頂樓 VIP 病房"}</nook_state>\n'
            '<nook_memory>{"add":["偏愛溫水"],"relationship_stage":"warming"}</nook_memory>'
        )
        visible, state_delta, memory_delta = ltm.strip_private_sidecars(raw)
        self.assertIn("溫水杯", visible)
        self.assertNotIn("nook_state", visible.lower())
        self.assertNotIn("nook_memory", visible.lower())
        self.assertNotIn("affection", visible)
        self.assertEqual(state_delta["affection"], 40)
        self.assertIn("偏愛溫水", json.dumps(memory_delta, ensure_ascii=False))
        server.history = [
            {"role": "user", "text": "可唔可以斟杯水？"},
            {"role": "assistant", "text": raw},
        ]
        server.long_term_memory = ltm.merge_memory(
            server.long_term_memory, memory_delta, band="大人", age=28, nsfw_on=True
        )
        pub = server.public_history()
        texts = "\n".join(m.get("text") or "" for m in pub["messages"])
        self.assertNotIn("<nook_state>", texts)
        self.assertNotIn("<nook_memory>", texts)
        self.assertNotIn("affection", texts)
        self.assertNotIn("LONG_TERM_MEMORY", texts)
        self.assertNotIn("SCENE_STATE", texts)
        self.assertIn("記住喇", texts)
        prompt = server.build_writer_user("早。", server.history)
        self.assertIn("LONG_TERM_MEMORY", prompt)
        self.assertIn("do not speak", prompt)
        self.assertIn("偏愛溫水", prompt)
        self.assertIn("SCENE_STATE", prompt)
        formatted = server.format_history(server.history)
        self.assertNotIn("<nook_memory>", formatted)
        self.assertNotIn("<nook_state>", formatted)
        # Image prompt path must not recitable-dump memory facts.
        self.assertNotIn("偏愛溫水", ss.state_visual_source(server.scene_state))

    def test_user_correction_replaces_old_fact(self) -> None:
        mem = ltm.merge_memory(
            ltm.default_memory(),
            {"add": ["偏愛紅茶"]},
            band="大人",
            age=28,
            nsfw_on=True,
        )
        mem = ltm.merge_memory(
            mem,
            {"correct": [{"from": "偏愛紅茶", "to": "偏愛綠茶"}]},
            user_turn="你記錯，我鍾意綠茶。",
            band="大人",
            age=28,
            nsfw_on=True,
        )
        texts = [f["text"] for f in mem["facts"]]
        self.assertTrue(any("綠茶" in item for item in texts), texts)
        self.assertFalse(any("紅茶" in item for item in texts), texts)

    def test_kids_and_teens_cannot_store_arousal_in_memory(self) -> None:
        for band, age in (("小朋友", 10), ("青少年", 16)):
            mem = ltm.merge_memory(
                ltm.default_memory(),
                {"add": ["興奮度好高", "喜歡被叫做晚晴姐姐"]},
                band=band,
                age=age,
                nsfw_on=True,
            )
            texts = " ".join(f["text"] for f in mem["facts"])
            self.assertNotIn("興奮", texts)
            self.assertNotIn("arousal", texts)
            self.assertIn("晚晴", texts)


class NarrationMarkupTests(unittest.TestCase):
    def test_markup_renders_to_classes_and_raw_tags_are_hidden(self) -> None:
        raw = (
            "{nar}夜燈好暖。{/nar}{thought}我會唔會靠得太近？{/thought}"
            "{act}我先托住你手臂。{/act}「慢慢嚟。」"
        )
        html = pm.render_prose_html(raw)
        self.assertIn('class="prose-nar"', html)
        self.assertIn('class="prose-thought"', html)
        self.assertIn('class="prose-act"', html)
        self.assertIn('class="prose-say"', html)
        self.assertIn("夜燈好暖。", html)
        self.assertIn("慢慢嚟。", html)
        self.assertNotIn("{nar}", html)
        self.assertNotIn("{/nar}", html)
        self.assertNotIn("{thought}", html)
        self.assertNotIn("{act}", html)
        self.assertNotIn("nook_state", html)
        self.assertNotIn("nook_memory", html)

    def test_unmarked_turn_displays_as_plain_escaped_text(self) -> None:
        raw = "得，我喺度。「你小心啲。」<script>x</script>"
        html = pm.render_prose_html(raw)
        self.assertEqual(
            html,
            "得，我喺度。「你小心啲。」&lt;script&gt;x&lt;/script&gt;",
        )
        self.assertNotIn("prose-nar", html)
        self.assertNotIn("prose-say", html)

    def test_index_html_has_original_classes_and_renderer(self) -> None:
        page = (UI / "static" / "index.html").read_text(encoding="utf-8")
        for token in (
            "prose-nar",
            "prose-thought",
            "prose-act",
            "prose-say",
            "function renderBody",
            "puppet-stage",
            "setPuppetImage",
        ):
            self.assertIn(token, page)

    def test_few_shots_with_markup_still_pass_bathroom_fixture(self) -> None:
        path = UI.parent / "hybrid" / "prompts" / "few_shots.txt"
        text = path.read_text(encoding="utf-8")
        good = text.split("例一（好", 1)[1].split("例二（壞", 1)[0]
        bad = text.split("例二（壞", 1)[1].split("例三", 1)[0]
        self.assertIn("{act}", good)
        self.assertTrue(ss.bathroom_progress_ok(good), good)
        self.assertFalse(ss.bathroom_progress_ok(bad), bad)


class PuppetImageBeatTests(_TmpDirs):
    def test_puppet_beat_prefers_state_fields_and_mid_shot(self) -> None:
        look = identity.load_look()
        state = ss.default_state(look=look, band="大人", age=28, nsfw_on=True)
        state["location"] = "套房洗手間"
        state["clothing"] = "白色護士制服，低跟工作鞋，素色名牌"
        state["pose_action"] = "在洗手間門口扶持"
        beat = image_gen.extract_beat(
            mode="puppet",
            hint="",
            recent_visual_text="企喺窗邊望住夜景，手端住熱茶再講兩句醫院樓下花園嗰棵舊樹。",
            last=None,
            look=look,
            style="柔光細緻動漫",
            nsfw=False,
            cover=True,
            scene_state=state,
        )
        self.assertEqual(beat.get("mode"), "puppet")
        self.assertIn("ensuite", (beat.get("scene") or "").lower())
        self.assertNotIn("window", (beat.get("pose") or "").lower())
        camera = (beat.get("camera") or "").lower()
        self.assertTrue("mid-shot" in camera or "mid-full" in camera, camera)
        self.assertIn("not a tight face close-up", camera)
        self.assertNotEqual(camera, (image_gen.PORTRAIT_BEAT.get("camera") or "").lower())
        pos, _, _ = image_gen.beat_to_prompts(look, beat)
        self.assertFalse(image_gen.contains_cjk(pos))
        self.assertIn("ensuite", pos.lower())
        self.assertFalse(
            image_gen.prompt_contains_chat_dump(
                pos,
                [{"role": "user", "text": "企喺窗邊望住夜景，手端住熱茶再講兩句醫院樓下花園嗰棵舊樹。"}],
            )
        )

    def test_visual_changed_detects_pose_and_beat_progress(self) -> None:
        a = ss.default_state(band="大人", age=28, nsfw_on=True)
        b = dict(a)
        self.assertFalse(ss.visual_changed(a, b))
        b["pose_action"] = "扶你起身"
        self.assertTrue(ss.visual_changed(a, b))
        b["pose_action"] = a["pose_action"]
        b["unfinished_beat"] = "扶去廁所，尚未到達"
        self.assertTrue(ss.visual_changed(a, b))




class PuppetStillFallbackTests(_TmpDirs):
    def test_stale_scene_url_falls_back_to_portrait(self) -> None:
        ident_dir = identity.ident_dir("lin_wanqing")
        portrait = ident_dir / "portrait.jpg"
        portrait.write_bytes(b"\xff\xd8\xff\xdb" + b"x" * 32)
        meta = identity.load_meta("lin_wanqing")
        meta["has_portrait"] = True
        meta["portrait_rel"] = "portrait.jpg"
        identity.save_meta(meta, "lin_wanqing")
        self.assertTrue(identity.has_portrait())
        server.save_puppet_still({
            "image_url": "/api/scene-images/missing-job.jpg",
            "job_id": "missing-job",
            "mode": "puppet",
        })
        info = server.public_puppet()
        self.assertEqual(info.get("image_url"), "/api/identity/portrait.jpg")
        self.assertEqual(info.get("source"), "identity")

    def test_existing_scene_still_is_kept(self) -> None:
        ident_dir = identity.ident_dir("lin_wanqing")
        portrait = ident_dir / "portrait.jpg"
        portrait.write_bytes(b"\xff\xd8\xff\xdb" + b"x" * 32)
        meta = identity.load_meta("lin_wanqing")
        meta["has_portrait"] = True
        meta["portrait_rel"] = "portrait.jpg"
        identity.save_meta(meta, "lin_wanqing")
        job_id = "keep-job"
        dest = image_gen.SCENE_DIR / job_id
        dest.mkdir(parents=True)
        (dest / "000.jpg").write_bytes(b"\xff\xd8\xff\xdb" + b"y" * 32)
        url = f"/api/scene-images/{job_id}.jpg"
        server.save_puppet_still({"image_url": url, "job_id": job_id, "mode": "puppet"})
        info = server.public_puppet()
        self.assertEqual(info.get("image_url"), url)
        self.assertEqual(info.get("source"), "story")

    def test_set_puppet_image_commits_url_only_after_load(self) -> None:
        page = (UI / "static" / "index.html").read_text(encoding="utf-8")
        start = page.index("function setPuppetImage")
        end = page.index("function applyPuppet", start)
        fn = page[start:end]
        self.assertIn("const onReady", fn)
        self.assertLess(fn.index("const onReady"), fn.index("puppetUrl = next"))
        self.assertNotIn("puppetImg.src = next;\n          puppetUrl = next", fn)
        # Official last-resort still lives in STAGE_FALLBACKS, not inside setPuppetImage.
        self.assertIn("puppet-placeholder.jpg", page)
        self.assertIn("STAGE_FALLBACKS", page)
        self.assertLess(page.index("STAGE_FALLBACKS"), start)




if __name__ == "__main__":
    unittest.main()
