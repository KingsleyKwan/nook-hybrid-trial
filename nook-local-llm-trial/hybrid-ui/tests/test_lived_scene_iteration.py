#!/usr/bin/env python3
"""Static structure tests for the lived-scene UI iteration (P0–P2)."""
from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INDEX = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
CASE = (ROOT / "static" / "case.html").read_text(encoding="utf-8")


def _fn(hay: str, start_token: str, end_token: str) -> str:
    start = hay.index(start_token)
    end = hay.index(end_token, start + 1)
    return hay[start:end]


def _css_block(hay: str, selector: str) -> str:
    start = hay.index(selector)
    brace = hay.index("{", start)
    depth = 0
    for i, ch in enumerate(hay[brace:], brace):
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return hay[start : i + 1]
    raise AssertionError(f"unclosed css for {selector}")


def _rgba_alphas(block: str) -> list[float]:
    out = []
    for match in re.finditer(r"rgba\(\s*11\s*,\s*16\s*,\s*22\s*,\s*([0-9.]+)\s*\)", block):
        out.append(float(match.group(1)))
    return out


class PuppetStageAndLogTests(unittest.TestCase):
    def test_stage_mask_clears_top_and_keeps_bottom_dark(self) -> None:
        block = _css_block(INDEX, ".stage::after")
        self.assertIn("42%", block)
        alphas = _rgba_alphas(block)
        self.assertGreaterEqual(len(alphas), 4, alphas)
        top = min(alphas[:4])
        bottom = alphas[-1]
        self.assertLess(top, 0.25, alphas)
        self.assertGreaterEqual(bottom, 0.75, alphas)
        self.assertLess(top, bottom)

    def test_early_turn_log_pins_bubbles_down(self) -> None:
        self.assertIn("#log.is-early", INDEX)
        early = _css_block(INDEX, "#log.is-early")
        self.assertIn("justify-content: flex-end", early)
        self.assertIn("function syncLogAlignment", INDEX)
        fn = _fn(INDEX, "function syncLogAlignment", "function renderHistoryWindow")
        self.assertIn("is-early", fn)
        self.assertIn("userTurns <= 2", fn)


class LedgerAndWriterTests(unittest.TestCase):
    def test_ledger_opens_as_frosted_floating_card(self) -> None:
        open_css = _css_block(INDEX, ".ledger-panel.is-open")
        self.assertIn("position: absolute", open_css)
        self.assertIn("backdrop-filter: blur(10px)", open_css)
        collapsed = _css_block(INDEX, ".ledger-panel.is-collapsed")
        self.assertIn("position: absolute", collapsed)
        self.assertIn("width: 22px", collapsed)
        self.assertIn('class="ledger-panel is-collapsed"', INDEX)

    def test_ledger_closes_on_outside_click(self) -> None:
        self.assertIn("setLedgerOpen(false)", INDEX)
        self.assertIn("ledgerPanel.contains(ev.target)", INDEX)
        self.assertIn('ev.key === "Escape"', INDEX)

    def test_writer_picker_uses_short_labels_in_dock(self) -> None:
        self.assertIn('id="writer-pick"', INDEX)
        self.assertIn('option value="grok"', INDEX)
        self.assertIn('option value="local"', INDEX)
        self.assertIn(">Grok</option>", INDEX)
        self.assertIn("本機 7B", INDEX)
        self.assertNotIn(">Grok 主筆</option>", INDEX)
        # The control lives in the 功能 dock, not the composer row.
        dock_start = INDEX.index('id="chips"')
        composer = INDEX.index('class="composer"')
        pick = INDEX.index('id="writer-pick"')
        self.assertLess(dock_start, pick)
        self.assertLess(pick, composer)


class StatuslineAndRedrawTests(unittest.TestCase):
    def test_refresh_status_does_not_clobber_gpu_or_image_progress(self) -> None:
        refresh = _fn(INDEX, "async function refreshStatus", "function renderLedger")
        self.assertIn("statusProgressLocked", refresh)
        self.assertIn("gpuStartPending", refresh)
        self.assertIn("puppetPoll", refresh)
        self.assertIn("imageJobActive", refresh)
        self.assertIn("顯示卡開緊", refresh)
        # The idle “生圖就緒” line must not win while a job is in flight.
        locked = refresh[refresh.index("} else if (locked)"):]
        # Inside the locked branch, llama+img is allowed only after GPU is ready
        # and no image/puppet job remains.
        self.assertIn("!puppetPoll && !imageJobActive", locked.split("} else if (s.gpu && s.gpu.ready)")[0])
        self.assertIn("function statusProgressLocked", INDEX)
        self.assertIn("beginImageJob", INDEX)
        self.assertIn("endImageJob", INDEX)

    def test_scene_bubble_has_redraw_control(self) -> None:
        redraw = "再畫呢幕"
        self.assertIn(redraw, INDEX)
        self.assertIn("function requestRedrawScene", INDEX)
        self.assertIn("button.scene-redraw", INDEX)
        self.assertIn('data-hint', INDEX)
        fn = _fn(INDEX, "async function requestScene", "async function requestLook")
        self.assertIn('postJson("/api/image"', fn)
        self.assertIn("hint: hint", fn)
        self.assertIn("beginImageJob", fn)
        self.assertIn("followGpuStart", fn)
        redraw_fn = _fn(INDEX, "function requestRedrawScene", "async function requestScene")
        self.assertIn('requestScene({ silent: true, hint:', redraw_fn)




class FreeImageUiTests(unittest.TestCase):
    def test_free_image_status_does_not_mark_gpu_pending(self) -> None:
        self.assertIn("function isFreeImageStatus", INDEX)
        self.assertIn("免費出圖緊", INDEX)
        self.assertIn("data.free_image", INDEX)
        mark = _fn(INDEX, "function markGpuStart", "async function followGpuStart")
        self.assertIn("isFreeImageStatus", mark)
        self.assertIn("gpu_fallback", mark)
        scene = _fn(INDEX, "async function requestScene", "async function requestLook")
        self.assertIn("if (nsfwOn)", scene)
        self.assertIn("免費出圖緊", scene)
        # SFW path without a KEEP portrait still wakes the card.
        self.assertIn("wake_only", scene)
        self.assertIn("autoImageOn && (identReady || nsfwOn)", INDEX)


class SceneHintPersistenceTests(unittest.TestCase):
    def test_scene_history_item_keeps_hint(self) -> None:
        import sys
        sys.path.insert(0, str(ROOT))
        import image_gen as img
        item = img.scene_history_item({
            "image_url": "/api/scene-images/abc.jpg",
            "job_id": "abc",
            "hint": "bedside lamp, copper hair",
        })
        self.assertEqual(item["hint"], "bedside lamp, copper hair")
        pub = img.public_job({"job_id": "abc", "status": "done", "hint": "bedside lamp, copper hair"})
        self.assertEqual(pub["hint"], "bedside lamp, copper hair")


class CaseEndingLayoutTests(unittest.TestCase):
    def test_mobile_ending_uses_tabs_instead_of_three_scrollers(self) -> None:
        self.assertIn('id="ending-tabs"', CASE)
        recap_label = "劇情回顧"
        chat_label = "查案對話"
        self.assertIn(recap_label, CASE)
        self.assertIn(chat_label, CASE)
        self.assertIn("@media (max-width: 768px)", CASE)
        mobile = CASE[CASE.index("@media (max-width: 768px)") : CASE.index("@media (min-width: 900px)")]
        self.assertIn("ending-view-recap .story", mobile)
        self.assertIn("display: none", mobile)
        self.assertIn("ending-view-recap", mobile)
        self.assertIn("ending-view-chat", mobile)
        self.assertIn("function setEndingView", CASE)
        self.assertIn("function syncRecapLayout", CASE)

    def test_desktop_recap_widens_shell_and_narrows_rails(self) -> None:
        self.assertIn("@media (min-width: 900px)", CASE)
        self.assertIn("max-width: 1120px", CASE)
        desktop = CASE[CASE.index("@media (min-width: 900px)") :]
        self.assertIn("minmax(160px, 200px)", desktop)
        self.assertIn("minmax(200px, 240px)", desktop)
        self.assertIn('grid-template-areas: "cast story case"', desktop)


if __name__ == "__main__":
    unittest.main()
