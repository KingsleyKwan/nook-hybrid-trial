#!/usr/bin/env python3
import hashlib
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


class DemoPinTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.secret = Path(self.tmp.name)
        self.owner_pin = "OWNER234"
        (self.secret / "access.pin").write_text(self.owner_pin + "\n")
        self.demo_pin = "DEMO5678"
        digest = hashlib.sha256(self.demo_pin.encode()).hexdigest()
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
                }
            ],
        }
        (self.secret / "demo-pins.json").write_text(json.dumps(payload), encoding="utf-8")
        self.env = mock.patch.dict(os.environ, {"NOOK_HYBRID_SECRET_DIR": str(self.secret)})
        self.env.start()
        import importlib
        import access_gate
        importlib.reload(access_gate)
        self.g = access_gate

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def test_owner_and_demo_resolve(self):
        owner = self.g.resolve_pin(self.owner_pin)
        demo = self.g.resolve_pin(self.demo_pin)
        self.assertEqual(owner["id"], "owner")
        self.assertEqual(owner["mode"], "companion")
        self.assertEqual(demo["id"], "demo-01")
        self.assertEqual(demo["mode"], "case")
        self.assertIs(demo["nsfw"], False)
        self.assertIsNone(self.g.resolve_pin("WRONG123"))

    def test_session_binds_account_and_legacy_owner(self):
        tok = self.g.issue_session("demo-01")
        self.assertEqual(self.g.session_account_id(tok), "demo-01")
        # legacy exp.sig still counts as owner
        exp = str(int(time.time()) + 3600)
        sig = __import__("hmac").new(self.g.session_key(), exp.encode(), hashlib.sha256).hexdigest()
        self.assertEqual(self.g.session_account_id(f"{exp}.{sig}"), "owner")

    def test_wrong_sig_rejected(self):
        tok = self.g.issue_session("demo-01")
        parts = tok.split(".")
        parts[-1] = "0" * len(parts[-1])
        self.assertIsNone(self.g.session_account_id(".".join(parts)))


if __name__ == "__main__":
    unittest.main()
