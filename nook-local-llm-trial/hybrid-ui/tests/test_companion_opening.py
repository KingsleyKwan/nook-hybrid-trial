#!/usr/bin/env python3
"""Companion opening copy and stills for the hybrid trial. No network."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

UI = Path(__file__).resolve().parents[1]
CAPTION2 = "林晚晴喺病床側停低，細聲問：「仲醒？有咩要幫手，而家講得㗎。」"


class CompanionOpeningFileTests(unittest.TestCase):
    def test_companion_json_copy_and_codepoints(self) -> None:
        raw = json.loads((UI / "openings" / "companion.json").read_text(encoding="utf-8"))
        self.assertEqual(raw["title"], "林晚晴 · 頂樓 VIP 病房")
        self.assertEqual(raw["start_label"], "開始傾")
        self.assertEqual(raw["skip_label"], "跳過開場")
        self.assertEqual(raw["frames"][0]["caption"], "夜雨拍住頂樓玻璃。病房燈偏暖，走廊再遠啲就好靜。")
        self.assertEqual(raw["frames"][1]["caption"], CAPTION2)
        self.assertEqual(ord("喺"), 0x55BA)
        self.assertIn("\u55ba", raw["frames"][1]["caption"])
        self.assertIn("\u35ce", raw["frames"][1]["caption"])  # 㗎
        self.assertNotIn("\u5589", raw["frames"][1]["caption"])  # 喉
        self.assertIn("\u54a9", raw["frames"][1]["caption"])  # 咩 as in 咩事, never 咥 U+54A5
        self.assertNotIn("\u54a5", raw["frames"][1]["caption"])
        self.assertEqual(raw["suggest_chips"][0], "嗯，仲醒。")
        self.assertEqual(ord(raw["suggest_chips"][0][0]), 0x55EF)
        self.assertEqual(
            raw["suggest_chips"],
            ["嗯，仲醒。", "外面仲落緊雨。", "你可唔可以坐低一陣？"],
        )

    def test_opening_stills_are_portrait_34(self) -> None:
        from PIL import Image

        for name in ("ward-window.jpg", "ward-bedside.jpg"):
            path = UI / "static" / "story-openings" / "companion" / name
            with Image.open(path) as im:
                self.assertEqual(im.size, (864, 1152), name)
            bak = path.with_name(path.name + ".geometric-placeholder.bak")
            self.assertTrue(bak.is_file(), f"missing backup {bak.name}")


class CompanionOpeningApiTests(unittest.TestCase):
    def test_server_passes_chips_and_new_skip(self) -> None:
        import sys

        sys.path.insert(0, str(UI))
        import server

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        server.history = []
        server.COMPANION_OPENING_FILE = UI / "openings" / "companion.json"
        server.COMPANION_OPENING_FLAG = root / "opening-seen.json"
        opening = server.companion_illustrated_opening()
        self.assertIsNotNone(opening)
        self.assertEqual(opening["skip_label"], "跳過開場")
        self.assertEqual(opening["frames"][1]["caption"], CAPTION2)
        self.assertEqual(
            opening["suggest_chips"],
            ["嗯，仲醒。", "外面仲落緊雨。", "你可唔可以坐低一陣？"],
        )


if __name__ == "__main__":
    unittest.main()
