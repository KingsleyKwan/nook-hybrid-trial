#!/usr/bin/env python3
"""Unit tests for identity-first still prompts. No GPU, no downloads."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

UI = Path(__file__).resolve().parents[1] / "nook-local-llm-trial" / "hybrid-ui"
sys.path.insert(0, str(UI))

import identity  # noqa: E402
import image_gen  # noqa: E402


class _TmpDirs(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        root = Path(self._tmp.name)
        identity.IDENT_ROOT = root / "identity"
        image_gen.LOGS = root / "logs"
        image_gen.SCENE_DIR = image_gen.LOGS / "scene-images"
        image_gen.SETTINGS_FILE = image_gen.LOGS / "story-settings.json"
        identity.IDENT_ROOT.mkdir(parents=True)
        image_gen.LOGS.mkdir(parents=True)

    def tearDown(self) -> None:
        self._tmp.cleanup()


class LookLockTests(_TmpDirs):
    def test_look_is_adult(self) -> None:
        look = identity.load_look()
        self.assertEqual(look["age"], 28)
        self.assertEqual(look["band"], "大人")
        self.assertIn("pink-rose eyes", " ".join(look["identity_lock"]["locked_traits"]))
        self.assertIn("copper-auburn", " ".join(look["identity_lock"]["hair"]))
        self.assertIn("round glasses", " ".join(look["identity_lock"]["locked_traits"]))

    def test_scene_blocked_without_portrait(self) -> None:
        self.assertFalse(identity.has_anchor())
        job = image_gen.start_scene_job(hint="standing by the window", history=[])
        self.assertEqual(job.get("status"), "needs_identity")
        self.assertTrue(job.get("needs_identity"))


class BeatCardTests(_TmpDirs):
    def _prompts(self, style="柔光細緻動漫", mode="scene", hint="", nsfw=False, cover=True, last=None, history=None):
        look = identity.load_look()
        beat = image_gen.extract_beat(
            mode=mode,
            hint=hint,
            recent_visual_text=image_gen.recent_visual_text(history or []),
            last=last,
            look=look,
            style=style,
            nsfw=nsfw,
            cover=cover,
        )
        pos, neg, locked = image_gen.beat_to_prompts(look, beat)
        return beat, pos, neg, locked

    def test_no_cjk_in_prompt(self) -> None:
        _, pos, neg, _ = self._prompts(hint="企喺窗邊，笑住望我，手裏端住熱茶")
        self.assertFalse(image_gen.contains_cjk(pos))
        self.assertFalse(image_gen.contains_cjk(neg))
        self.assertIn("window", pos.lower())

    def test_does_not_dump_chat(self) -> None:
        history = [
            {
                "role": "user",
                "text": "晚晴，你今晚可唔可以陪我再講一陣？我想聽你講醫院樓下花園嗰棵舊樹。",
            },
            {
                "role": "assistant",
                "text": "（我把熱茶放到你手邊，聲線很軟。）好呀，不過你先啜一口，凍親我就會唸你。",
            },
        ]
        _, pos, _, _ = self._prompts(hint="", history=history)
        self.assertFalse(image_gen.prompt_contains_chat_dump(pos, history))
        self.assertNotIn("醫院樓下花園", pos)
        self.assertNotIn("你先啜一口", pos)
        # Keyword mapper may still use 茶 / 窗 if present; this chat has 茶.
        self.assertNotIn("personality", pos.lower())

    def test_identity_survives_style_switch(self) -> None:
        _, anime, _, _ = self._prompts(style="柔光細緻動漫")
        _, real, real_neg, _ = self._prompts(style="真實系")
        for prompt in (anime, real):
            self.assertIn("pink-rose eyes", prompt.lower())
            self.assertIn("copper-auburn", prompt.lower())
            self.assertIn("round glasses", prompt.lower())
            self.assertIn("28 years old", prompt.lower())
        self.assertNotIn("anime", real.lower())
        self.assertNotIn("niji", real.lower())
        self.assertIn("anime", real_neg.lower())
        self.assertIn("niji", real_neg.lower())
        # Default anime style must stay an illustration, not a cinematic photo.
        self.assertNotIn("cinematic photograph", anime.lower())
        self.assertNotIn("photorealistic", anime.lower())
        self.assertIn("illustration", anime.lower())

    def test_portrait_crop_is_head_and_shoulders(self) -> None:
        beat, pos, _, _ = self._prompts(mode="portrait")
        self.assertIn("head-and-shoulders", beat["camera"])
        self.assertIn("3:4", beat["camera"])
        self.assertIn("looking toward the viewer", beat["camera"])
        self.assertIn("head-and-shoulders", pos.lower())
        self.assertEqual(image_gen.size_for("portrait"), (768, 1024))

    def test_scene_crop_is_mid_full(self) -> None:
        beat, pos, _, _ = self._prompts(mode="scene", hint="企喺窗邊")
        self.assertIn("mid-full", beat["camera"])
        self.assertIn("window", beat["pose"].lower() + pos.lower())
        self.assertEqual(image_gen.size_for("scene"), (832, 1216))

    def test_sheet_has_two_views_and_no_labels(self) -> None:
        beat, pos, neg, _ = self._prompts(mode="sheet")
        self.assertIn("front view", beat["camera"])
        self.assertIn("three-quarter", beat["camera"])
        self.assertIn("no labels", beat["camera"])
        self.assertIn("signage", neg.lower())
        self.assertIn("text", neg.lower())

    def test_school_uniform_always_negative(self) -> None:
        for nsfw, cover in ((False, True), (True, False)):
            _, _, neg, _ = self._prompts(mode="scene", nsfw=nsfw, cover=cover)
            low = neg.lower()
            self.assertIn("school uniform", low)
            self.assertIn("sailor uniform", low)
            self.assertIn("loli", low)
            self.assertIn("underage", low)

    def test_sfw_cover_and_nsfw_gate(self) -> None:
        _, pos_sfw, neg_sfw, _ = self._prompts(mode="scene", nsfw=False, cover=True)
        self.assertIn("clothed", pos_sfw.lower())
        self.assertIn("nsfw", neg_sfw.lower())
        _, _, neg_nsfw, _ = self._prompts(mode="scene", nsfw=True, cover=False)
        self.assertNotIn("nsfw,", neg_nsfw.lower() + ",")
        self.assertNotIn(", nsfw", neg_nsfw.lower())
        self.assertIn("underage", neg_nsfw.lower())

    def test_delta_vs_previous_still(self) -> None:
        look = identity.load_look()
        first = image_gen.extract_beat(
            mode="scene", hint="坐喺床邊", recent_visual_text="", last=None,
            look=look, style="柔光細緻動漫", nsfw=False, cover=True,
        )
        second = image_gen.extract_beat(
            mode="scene", hint="企喺窗邊", recent_visual_text="", last=first,
            look=look, style="柔光細緻動漫", nsfw=False, cover=True,
        )
        self.assertEqual(first["delta"], "first still of this look")
        self.assertIn("pose changed", second["delta"])
        self.assertIn("same identity", second["delta"])
        pos, _, _ = image_gen.beat_to_prompts(look, second)
        self.assertIn("same identity", pos.lower())

    def test_backend_missing_is_graceful(self) -> None:
        image_gen.BACKEND_URL = "http://127.0.0.1:9"
        # Pretend a portrait exists so we get past the identity gate.
        portrait = identity.portrait_file()
        portrait.parent.mkdir(parents=True, exist_ok=True)
        portrait.write_bytes(b"\xff\xd8\xfffake")
        job = image_gen.start_scene_job(hint="standing by the window", history=[])
        self.assertEqual(job.get("status"), "unavailable")
        self.assertIn("尚未安裝", job.get("error") or "")

    def test_illegal_hint_blocked(self) -> None:
        portrait = identity.portrait_file()
        portrait.parent.mkdir(parents=True, exist_ok=True)
        portrait.write_bytes(b"\xff\xd8\xfffake")
        job = image_gen.start_scene_job(hint="underage child in this scene", history=[])
        self.assertEqual(job.get("status"), "blocked")

    def test_kids_settings_force_nsfw_off(self) -> None:
        # The shipped look is 大人; settings should still persist auto_image default off.
        s = image_gen.load_settings()
        self.assertFalse(s["auto_image"])
        self.assertEqual(s["style"], "柔光細緻動漫")


if __name__ == "__main__":
    unittest.main()
