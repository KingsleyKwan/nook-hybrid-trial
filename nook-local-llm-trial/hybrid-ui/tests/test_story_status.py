#!/usr/bin/env python3
"""Status-sidecar parsing, merge, and public panel rendering."""
from __future__ import annotations

import unittest
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import case_engine as ce
import story_status as st


class StoryStatusTests(unittest.TestCase):
    def test_parse_and_strip_sidecar(self) -> None:
        raw = '雨未停。「我喺大廳。」\n<nook_status>{"location":"大廳","time":"深夜","unknown":"drop"}</nook_status>'
        visible, delta = st.parse_status_sidecar(raw)
        self.assertEqual(visible, "雨未停。「我喺大廳。」")
        self.assertIsNotNone(delta)
        self.assertEqual(delta["location"], "大廳")
        self.assertEqual(delta["time"], "深夜")
        self.assertNotIn("unknown", delta)

    def test_unclosed_tag_is_dropped(self) -> None:
        visible, delta = st.parse_status_sidecar('正文<nook_status>{"location":')
        self.assertEqual(visible, "正文")
        self.assertIsNone(delta)

    def test_merge_leaves_blank_text_unchanged(self) -> None:
        base = st.sanitize_ledger({"location": "大廳", "time": "夜晚", "items": ["茶"]})
        out = st.merge_ledger(base, {"location": "", "items": ["熱毛巾"]})
        self.assertEqual(out["location"], "大廳")
        self.assertEqual(out["items"], ["熱毛巾"])

    def test_case_panel_includes_clues_and_hides_empty(self) -> None:
        case = ce.load_case("sea-mist-inn")
        state = ce.new_state(case)
        state["clues"] = ["cold_tea"]
        state["ledger"] = st.merge_ledger(state["ledger"], {"location": "西側練習室"})
        panel = st.case_panel(case, state)
        self.assertEqual(panel["title"], "查案手記")
        labels = [f["label"] for f in panel["fields"]]
        self.assertIn("位置", labels)
        self.assertIn("隨身", labels)
        values = " ".join(f["value"] for f in panel["fields"])
        self.assertIn("已涼嘅茶", values)
        self.assertNotIn("安眠藥水", values)
        self.assertNotIn("culprit_id", values)

    def test_companion_panel_maps_scene_state(self) -> None:
        panel = st.companion_panel({
            "location": "套房洗手間",
            "mood": "略為緊張",
            "relationship_stage": "warming",
            "clothing": "白色護士制服",
        })
        self.assertEqual(panel["title"], "現場手記")
        blob = str(panel["fields"])
        self.assertIn("套房洗手間", blob)
        self.assertIn("逐漸熟絡", blob)

    def test_relationship_stage_note_follows_latest_label(self) -> None:
        name = st.DEFAULT_COMPANION["relations"][0]["name"]
        care = st.companion_panel({"relationship_stage": "professional-care"})
        warm = st.companion_panel({"relationship_stage": "warming"})
        care_rel = next(f["value"] for f in care["fields"] if f["key"] == "relations")
        warm_rel = next(f["value"] for f in warm["fields"] if f["key"] == "relations")
        self.assertEqual(
            care_rel,
            name + "（" + st.RELATION_STAGE_LABELS["professional-care"] + "）",
        )
        self.assertEqual(
            warm_rel,
            name + "（" + st.RELATION_STAGE_LABELS["warming"] + "）",
        )
        self.assertNotEqual(care_rel, warm_rel)

    def test_case_sidecar_status_key(self) -> None:
        delta = st.extract_status_from_case_sidecar({"discover": ["cold_tea"], "status": {"schedule": "聽第二輪"}})
        self.assertEqual(delta["schedule"], "聽第二輪")

    def test_illustrated_opening_is_original_cantonese(self) -> None:
        case = ce.load_case("sea-mist-inn")
        opening = ce.public_illustrated_opening(case, ce.new_state(case))
        self.assertIsNotNone(opening)
        self.assertGreaterEqual(len(opening["frames"]), 3)
        captions = " ".join(f["caption"] for f in opening["frames"])
        self.assertIn("海霧莊", captions)
        self.assertNotIn("哈娜", captions)
        self.assertNotIn("HANA", captions)
        self.assertIsNone(ce.public_illustrated_opening(case, {"opening_seen": True}))


if __name__ == "__main__":
    unittest.main()
