import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from p0 import prepare_entry


class PrepareEntryTest(unittest.TestCase):
    def test_mock_device_and_apk_checked_without_connecting(self):
        with tempfile.TemporaryDirectory() as directory, patch("p0.device.adb", side_effect=AssertionError):
            from examples.prepare_simulation import make_request
            request = make_request(Path(directory))
            result = prepare_entry.run(request)
            self.assertEqual(result["status"], "ready")
            self.assertEqual(result["evidence_kind"], "simulated")
            self.assertEqual(result["differences"], [])
            self.assertTrue((Path(request["root"]) / "pilot.json").is_file())

    def test_recovery_reports_exact_field_and_preserves_binding(self):
        from examples.prepare_simulation import make_request
        with tempfile.TemporaryDirectory() as directory:
            request = make_request(Path(directory))
            initial = prepare_entry.run(request)
            request.update(action="recheck")
            drift = {**request, "observation": {**request["observation"], "version": "2"},
                     "context": {**request["context"], "role": "访客"}}
            result = prepare_entry.run(drift)
            self.assertEqual(result["status"], "blocked")
            self.assertIn("预期 1.0，实际 2", " ".join(result["differences"]))
            self.assertIn("预期 查询员，实际 访客", " ".join(result["differences"]))
            self.assertEqual(result["recovery"], "返回列表并清空查询条件")
            self.assertEqual(prepare_entry.run(request), initial)

    def test_blank_core_goal_or_write_lookup_cannot_replace_binding(self):
        from examples.prepare_simulation import make_request
        with tempfile.TemporaryDirectory() as directory:
            request = make_request(Path(directory))
            initial = prepare_entry.run(request)
            for changes in (dict(goal=None), dict(mode="write", lookup=" ")):
                with self.subTest(changes=changes), self.assertRaises(ValueError):
                    prepare_entry.run({**request, "pilot": {**request["pilot"], **changes}})
            self.assertEqual(prepare_entry.run({**request, "action": "recheck"}), initial)

    def test_live_and_simulated_bindings_cannot_mix(self):
        from examples.prepare_simulation import make_request
        with tempfile.TemporaryDirectory() as directory, patch("p0.device.adb", side_effect=AssertionError):
            request = make_request(Path(directory))
            prepare_entry.run(request)
            for action in ("bind", "recheck"):
                with self.subTest(action=action), self.assertRaises(ValueError):
                    prepare_entry.run({**request, "action": action, "evidence_kind": "live"})
