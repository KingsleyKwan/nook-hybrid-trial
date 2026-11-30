#!/usr/bin/env python3
import time
import unittest
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import case_engine as ce


class CaseEngineTests(unittest.TestCase):
    def setUp(self):
        self.case = ce.load_case("sea-mist-inn")
        self.t0 = 1_000_000.0

    def test_case_is_sfw_and_original(self):
        self.assertFalse(self.case.get("nsfw"))
        self.assertEqual(self.case["culprit_id"], "cheng_kewei")
        text = str(self.case)
        self.assertNotIn("毛利", text)
        self.assertNotIn("黑衣組織", text)
        self.assertNotIn("灰原", text)

    def test_public_state_hides_truth(self):
        st = ce.new_state(self.case, now=self.t0)
        pub = ce.public_state(self.case, st)
        blob = str(pub)
        self.assertNotIn("程可薇暗中", blob)
        self.assertNotIn("culprit_id", blob)
        self.assertNotIn("安眠藥水", blob)
        self.assertFalse(pub["ended"])
        self.assertFalse(pub["case"]["nsfw"])

    def test_advance_by_turns(self):
        st = ce.new_state(self.case, now=self.t0)
        last = None
        for _ in range(6):
            last = ce.on_user_turn(self.case, st, now=self.t0 + 10)
        self.assertIsNotNone(last)
        self.assertEqual(st["act_id"], "act2")
        self.assertEqual(st["user_turns_in_act"], 0)

    def test_advance_by_time_without_enough_turns(self):
        st = ce.new_state(self.case, now=self.t0)
        ce.on_user_turn(self.case, st, now=self.t0 + 1)
        self.assertEqual(st["act_id"], "act1")
        moved = ce.maybe_advance(self.case, st, now=self.t0 + 480)
        self.assertIsNotNone(moved)
        self.assertEqual(st["act_id"], "act2")

    def test_cannot_skip_to_end_in_one_step(self):
        st = ce.new_state(self.case, now=self.t0)
        ce.maybe_advance(self.case, st, now=self.t0 + 480)
        self.assertEqual(st["act_id"], "act2")

    def test_accuse_blocked_before_act4(self):
        st = ce.new_state(self.case, now=self.t0)
        rec = ce.accuse(self.case, st, "cheng_kewei", "茶裡有安眠藥，她經閣樓進去，佈置成意外，因為旅店要被賣掉。")
        self.assertFalse(rec["ok"])
        self.assertFalse(st["ended"])

    def _to_act(self, st, act_id, now):
        # Walk acts using the time trigger without ending.
        guard = 0
        t = now
        while st["act_id"] != act_id and guard < 10:
            t += 480
            ce.maybe_advance(self.case, st, now=t)
            guard += 1
        self.assertEqual(st["act_id"], act_id)

    def test_clear_requires_culprit_and_three_points(self):
        st = ce.new_state(self.case, now=self.t0)
        self._to_act(st, "act4", self.t0)
        rec = ce.accuse(self.case, st, "cheng_kewei", "程可薇在茶裡落安眠藥水，再經閣樓維修通道入房，把窗簾銅杆佈置成雷雨意外，想保住要被收購嘅旅店。")
        self.assertTrue(rec["ok"])
        self.assertTrue(rec["cleared"])
        self.assertGreaterEqual(len(rec["points"]), 3)
        recap = ce.recap(self.case, st)
        self.assertTrue(recap["available"])
        self.assertEqual(recap["culprit"], "程可薇")

    def test_wrong_culprit_fails_even_with_method(self):
        st = ce.new_state(self.case, now=self.t0)
        self._to_act(st, "act5", self.t0)
        rec = ce.accuse(self.case, st, "su_qinglan", "茶裡有藥，又經閣樓入去佈置意外，因為旅店要被賣。")
        self.assertTrue(rec["ok"])
        self.assertFalse(rec["cleared"])
        self.assertEqual(st["ending"], "unsolved")

    def test_incomplete_explanation_fails(self):
        st = ce.new_state(self.case, now=self.t0)
        self._to_act(st, "act5", self.t0)
        rec = ce.accuse(self.case, st, "cheng_kewei", "就係佢做嘅，我肯定。")
        self.assertTrue(rec["ok"])
        self.assertFalse(rec["cleared"])

    def test_sidecar_discovers_clue_and_is_stripped(self):
        st = ce.new_state(self.case, now=self.t0)
        visible, side = ce.extract_case_sidecar("杯仲有餘溫。<nook_case>{\"discover\":[\"cold_tea\"],\"branch\":\"letter\"}</nook_case>")
        self.assertEqual(visible, "杯仲有餘溫。")
        ce.apply_sidecar(self.case, st, side)
        self.assertIn("cold_tea", st["clues"])
        self.assertIn("letter", st["branches"])
        self.assertIn("rejected_score", st["clues"])

    def test_writer_inject_does_not_name_culprit_as_fact(self):
        st = ce.new_state(self.case, now=self.t0)
        ce.select_character(self.case, st, "cheng_kewei")
        text = ce.writer_private_inject(self.case, st)
        self.assertIn("程可薇", text)  # talking to her
        self.assertIn("唔可以承認或洩露真正兇手", text)
        pub = str(ce.public_state(self.case, st))
        self.assertNotIn("私下真實", pub)

    def test_final_act_can_lapse_unsolved(self):
        st = ce.new_state(self.case, now=self.t0)
        self._to_act(st, "act5", self.t0)
        entered = st["act_entered_at"]
        st["user_turns_in_act"] = 6
        # force_end uses wall clock; patch via entered_at in the past by calling maybe then force with monkey
        st["act_entered_at"] = time.time() - 500
        ce.force_end_unsolved(self.case, st)
        self.assertTrue(st["ended"])
        self.assertFalse(st["cleared"])


if __name__ == "__main__":
    unittest.main()
