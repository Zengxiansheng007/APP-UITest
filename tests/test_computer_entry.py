import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from examples.prepare_simulation import make_request as prepare_request
from p0.prepare_entry import run as prepare
from p0.public import invoke


class ComputerEntryTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.assertEqual(prepare(prepare_request(self.root))["status"], "ready")

    def test_reopen_and_transcribe_simulated_order_row_from_event(self):
        from examples.computer_simulation import make_request
        from p0.computer_entry import run
        saved = run(make_request(self.root))
        ref = dict(root=str(self.root), mode="computer", recording=saved["recording"])
        reopened = run(dict(ref, action="open"))
        self.assertEqual(reopened["event_count"], 1)
        self.assertEqual(reopened["evidence_kind"], "simulated")
        request = dict(ref, action="transcribe", branch="android-appium")
        candidate = invoke("test-case-authoring", request)["result"]
        step, = candidate["steps"]
        self.assertIn("澄清", step["gap"])
        event = json.loads((self.root / step["source"]).read_text(encoding="utf-8"))
        self.assertEqual(event["observed_after"], {"page": "detail", "order_id": "SIM-A001"})
        self.assertEqual(event["kind"], "tap")
        self.assertTrue(event["started"] <= event["sent"] <= event["finished"])
        folder = self.root / ref["recording"]
        before, after = [folder / event[phase] for phase in ("before", "after")]
        self.assertTrue(before.read_bytes().startswith(b"\x89PNG"))
        self.assertNotEqual(before.read_bytes(), after.read_bytes())
        request["annotations"] = {"1": {"action": "点按 SIM-A001 订单行", "expected": "详情显示 SIM-A001"}}
        result = invoke("test-case-authoring", request)["result"]
        self.assertEqual(result["steps"][0]["gap"], "")
        self.assertEqual(result["steps"][0]["source"], step["source"])
        after.unlink()
        missing = invoke("test-case-authoring", request)["result"]
        self.assertIn("补录", missing["steps"][0]["gap"])

    def test_bound_simulated_pilot_rejects_default_device_screen(self):
        from p0.computer import ComputerRecording
        with self.assertRaisesRegex(ValueError, "模拟"):
            ComputerRecording.start(self.root)
        self.assertFalse((self.root / "recordings").exists())

    def test_tap_outside_row_keeps_the_list_as_observed(self):
        from examples.computer_simulation import make_request
        from p0.computer_entry import run
        request = make_request(self.root)
        request["events"][0]["x"] = 1
        saved = run(request)
        event = json.loads((self.root / saved["recording"] / "event-0001.json").read_text(encoding="utf-8"))
        self.assertEqual(event["observed_after"]["page"], "list")
