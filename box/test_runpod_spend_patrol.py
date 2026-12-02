"""Unit tests for Runpod spend-patrol duplicate-stop and blind-log TTL."""

from __future__ import annotations

import importlib.util
import unittest
from pathlib import Path


def _load():
    loc = Path(__file__).resolve().parent / "runpod-spend-patrol.py"
    spec = importlib.util.spec_from_file_location("runpod_spend_patrol", loc)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


P = _load()


class DuplicateRunningStopTests(unittest.TestCase):
    def test_stops_extra_same_class_keeps_volume_and_earlier(self):
        earlier = {
            "id": "c7bc4h867c1x1q",
            "name": "nook-hybrid-trial-a40",
            "status": "RUNNING",
            "gpu": "NVIDIA A40",
            "volumeIds": [P.VOLUME_ID],
            "startedAt": "2026-12-02T02:41:37Z",
            "createdAt": "2026-11-26T16:17:56Z",
        }
        later = {
            "id": "d76k58vpx9uzf7",
            "name": "nook-hybrid-trial-a40",
            "status": "RUNNING",
            "gpu": "NVIDIA A40",
            "volumeIds": [P.VOLUME_ID],
            "startedAt": "2026-12-02T02:41:38Z",
            "createdAt": "2026-12-02T02:41:38Z",
        }
        h100 = {
            "id": "sd5mb75m4rk6yr",
            "name": "nook-hybrid-trial-h100-sxm",
            "status": "RUNNING",
            "gpu": "NVIDIA H100 80GB HBM3",
            "volumeIds": [P.VOLUME_ID],
            "startedAt": "2026-11-26T16:25:10Z",
        }
        keepers, stops = P.duplicate_running_stop_plan([later, earlier, h100])
        self.assertEqual([k["id"] for k in keepers], ["c7bc4h867c1x1q"])
        self.assertEqual([s["id"] for s in stops], ["d76k58vpx9uzf7"])
        # H100 is a different class with only one running: not stopped.
        self.assertTrue(all(s["id"] != "sd5mb75m4rk6yr" for s in stops))

    def test_prefers_volume_mounted_keeper_even_if_later(self):
        with_vol = {
            "id": "main-a40",
            "name": "nook-hybrid-trial-a40",
            "status": "RUNNING",
            "gpuId": "NVIDIA A40",
            "volumeIds": [P.VOLUME_ID],
            "startedAt": "2026-12-02T03:00:00Z",
        }
        no_vol = {
            "id": "empty-a40",
            "name": "nook-hybrid-trial-a40",
            "status": "RUNNING",
            "gpuId": "NVIDIA A40",
            "volumeIds": [],
            "startedAt": "2026-12-02T02:00:00Z",
        }
        keepers, stops = P.duplicate_running_stop_plan([no_vol, with_vol])
        self.assertEqual(keepers[0]["id"], "main-a40")
        self.assertEqual(stops[0]["id"], "empty-a40")

    def test_single_running_pod_is_not_stopped_as_duplicate(self):
        one = {
            "id": "c7bc4h867c1x1q",
            "name": "nook-hybrid-trial-a40",
            "status": "RUNNING",
            "gpu": "NVIDIA A40",
            "volumeIds": [P.VOLUME_ID],
            "startedAt": "2026-12-02T02:41:37Z",
        }
        keepers, stops = P.duplicate_running_stop_plan([one])
        self.assertEqual(keepers, [])
        self.assertEqual(stops, [])


class BlindLogTtlTests(unittest.TestCase):
    def test_stops_after_35_minutes_when_logs_unreadable(self):
        self.assertEqual(P.BLIND_LOG_TTL_MS, 35 * 60 * 1000)
        self.assertFalse(P.should_blind_log_stop(True, P.BLIND_LOG_TTL_MS + 1))
        self.assertFalse(P.should_blind_log_stop(False, P.BLIND_LOG_TTL_MS - 1))
        self.assertFalse(P.should_blind_log_stop(False, None))
        self.assertTrue(P.should_blind_log_stop(False, P.BLIND_LOG_TTL_MS))
        self.assertTrue(P.should_blind_log_stop(False, 73 * 60 * 1000))

    def test_helpers_never_delete_volume_or_start_stray(self):
        src = Path(__file__).resolve().parent.joinpath("runpod-spend-patrol.py").read_text()
        self.assertIn('VOLUME_ID = "caibw5rf7f"', src)
        self.assertIn('STRAY_IDS = {"hupmwssi0x66u7"}', src)
        self.assertNotIn("pod delete", src)
        self.assertNotIn('"action": "start"', src)
        self.assertNotIn("pod start", src)
        # Patrol may Stop but must not start or delete the volume.
        self.assertNotIn("network-volume delete", src)
        self.assertNotIn("network-volume remove", src)
        self.assertIn('"action": "stop"', src)  # stop_pod_rest only


if __name__ == "__main__":
    unittest.main()
