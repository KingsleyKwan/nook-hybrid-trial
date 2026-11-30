#!/usr/bin/env python3
"""Off-pod Grok chat should not wait on a GPU; image / 本機 7B waits in-thread."""
from __future__ import annotations

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INDEX = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
CASE = (ROOT / "static" / "case.html").read_text(encoding="utf-8")
CHAT = (ROOT / "chat_stream.py").read_text(encoding="utf-8")


class DeferGpuUiTests(unittest.TestCase):
    def test_index_has_in_thread_gpu_status_and_no_full_page_hold(self) -> None:
        self.assertIn("顯示卡開緊", INDEX)
        self.assertIn("出緊圖", INDEX)
        self.assertIn("gpuStatusText", INDEX)
        self.assertIn("pollGenericJob", INDEX)
        self.assertIn("notifyWriter", INDEX)
        self.assertIn("reloginIfNeeded", INDEX)
        self.assertIn("gpu_starting", INDEX)
        self.assertNotIn("location.replace(\"/?waking=1\")", INDEX)
        self.assertNotIn("開緊機", INDEX)

    def test_case_has_in_thread_gpu_status(self) -> None:
        self.assertIn("顯示卡開緊", CASE)
        self.assertIn("gpuStatusText", CASE)
        self.assertIn("pollGenericJob", CASE)
        self.assertIn("notifyWriter", CASE)
        self.assertIn("gpu_starting", CASE)

    def test_writer_pick_notifies_without_blocking_the_page(self) -> None:
        self.assertIn('getElementById("writer-pick")', INDEX)
        self.assertIn("/api/writer", INDEX)
        self.assertIn('getElementById("writer-pick")', CASE)
        self.assertIn("/api/writer", CASE)

    def test_grok_is_the_default_writer_and_local_is_opt_in(self) -> None:
        self.assertIn('normalize_writer', CHAT)
        self.assertIn('return "grok"', CHAT)
        self.assertIn("本機 7B", INDEX)
        self.assertIn('option value="grok"', INDEX)
        self.assertIn('option value="local"', INDEX)

    def test_chat_does_not_require_a_gpu_backend_for_grok(self) -> None:
        # The companion page posts writer from the picker; Grok is the default
        # and the GPU wait / retry path is only entered when pending/gpu_starting.
        self.assertIn('writer: writer, stream: true', INDEX)
        self.assertIn("if (data && (data.gpu_starting || data.pending) && data.job_id)", INDEX)
        self.assertIn("if (writer === \"local\") await reloginIfNeeded()", INDEX)

    def _fn(self, hay: str, start_token: str, end_token: str) -> str:
        start = hay.index(start_token)
        end = hay.index(end_token, start + 1)
        return hay[start:end]

    def test_scene_without_identity_still_requests_gpu_wake(self) -> None:
        fn = self._fn(INDEX, "async function requestScene", "async function requestLook")
        gate = fn.index("if (!identReady)")
        post = fn.find("/api/image", gate)
        ret = fn.find("return;", gate)
        self.assertNotEqual(post, -1)
        self.assertNotEqual(ret, -1)
        self.assertLess(post, ret)
        self.assertIn("wake_only", fn[gate:ret])
        self.assertIn("生成樣貌", fn[gate:ret])
        self.assertIn("上傳樣貌", fn[gate:ret])
        self.assertNotIn("identReady = true", fn[gate:ret])
        self.assertIn("followGpuStart", fn[gate:ret])

    def test_writer_change_keeps_starting_status(self) -> None:
        self.assertIn("gpuStartPending", INDEX)
        self.assertIn("followGpuStart", INDEX)
        refresh = self._fn(INDEX, "async function refreshStatus", "function renderLedger")
        self.assertIn("gpuStartPending", refresh)
        self.assertIn("顯示卡開緊", refresh)
        self.assertIn("no_capacity", refresh)
        handler = self._fn(INDEX, 'writerPick.addEventListener("change"', "btnStyle.addEventListener")
        self.assertIn("notifyWriter", handler)
        self.assertIn("followGpuStart", handler)
        self.assertIn("顯示卡開緊", handler)
        case_handler = self._fn(CASE, 'writerPick.addEventListener("change"', "const btnAuto")
        self.assertIn("followGpuStart", case_handler)

    def test_look_generation_still_polls_pending_job(self) -> None:
        fn = self._fn(INDEX, "async function requestLook", "btnScene.addEventListener")
        self.assertIn("/api/identity/candidates", fn)
        self.assertIn("pollJob", fn)
        self.assertIn("data.job_id", fn)

    def test_grok_only_writer_does_not_follow_gpu_start(self) -> None:
        handler = self._fn(INDEX, 'writerPick.addEventListener("change"', "btnStyle.addEventListener")
        self.assertIn('if (writer === "local")', handler)
        self.assertIn("gpuStartPending = false", handler)
        self.assertIn('writer: writer, stream: true', INDEX)



if __name__ == "__main__":
    unittest.main()
