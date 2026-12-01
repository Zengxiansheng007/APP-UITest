import base64
import hashlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from examples.explore_simulation import drive, make_trial
from examples.prepare_simulation import make_request
from p0.__main__ import main
from p0.public import invoke


PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aN1sAAAAASUVORK5CYII=")


class ExploreRecovery(unittest.TestCase):
    def test_rebind_cannot_damage_publication(self):
        from p0.publication import read_active
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            make_trial(root)
            binding = (root / "pilot.json").read_bytes()
            request = make_request(root)
            request["pilot"]["recovery"] = "another procedure"
            for observed in ({}, request["observation"]):
                result = invoke("app-prepare", dict(request, observation=observed))
                self.assertEqual(result["status"], "invalid")
                self.assertEqual((root / "pilot.json").read_bytes(), binding)
                read_active(root)

    def assert_png(self, observation, folder):
        path = folder / observation["screenshot"]
        self.assertEqual(path.parent, folder)
        self.assertEqual(path.read_bytes(), PNG)
        self.assertEqual(observation["screenshot_sha256"], hashlib.sha256(PNG).hexdigest())

    def test_prepare_cli_captures_observe_bytes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            request = make_request(root)
            observed = dict(request.pop("observation"), screenshot=PNG)
            request["evidence_kind"] = "live"
            path = root / "request.json"
            path.write_text(json.dumps(request), encoding="utf-8")
            output = io.BytesIO()
            with patch("p0.device.observe", return_value=observed), patch.object(sys, "argv", [
                    "p0", "invoke", "app-prepare", "--request", str(path)]), patch("sys.stdout") as console:
                console.buffer = output
                self.assertEqual(main(), 0)
            start = json.loads(output.getvalue())["result"]
            self.assert_png(start["observation"], root / "preparations" / start["attempt"])

    def test_bytes_in_exploration_start_and_interrupted_verification(self):
        with tempfile.TemporaryDirectory() as tmp:
            request = make_trial(Path(tmp))
            request["observation"]["screenshot"] = PNG
            with patch("p0.verify_entry.run", side_effect=OSError("offline reader busy")):
                state, calls = drive(request)
            self.assertEqual((state["status"], calls.count("appium_gesture")), ("pending", 1))
            folder = Path(state["report"]).parent
            trace = json.loads((folder / "report.json").read_text("utf-8"))
            self.assert_png(trace["start"], folder)
            resumed = invoke("app-explore", dict(request, action="recheck", attempt=state["attempt"]))["result"]
            self.assertEqual((resumed["status"], resumed["next"]), ("passed", None))
            final = json.loads((folder / "report.json").read_text("utf-8"))
            self.assertEqual(final["calls"], trace["calls"])
            evidence = invoke("app-evidence", dict(request, kind="exploration", attempt=state["attempt"]))
            self.assertEqual(evidence["result"]["start_screenshot"], str(folder / "start.png"))

    def test_reader_failure_after_final_receipt_is_recoverable(self):
        with tempfile.TemporaryDirectory() as tmp:
            request = make_trial(Path(tmp))
            with patch("p0.verify_entry.run", side_effect=OSError("offline reader busy")):
                state, calls = drive(request)
            self.assertEqual(state["status"], "pending")
            resumed = invoke("app-explore", dict(request, action="recheck", attempt=state["attempt"]))["result"]
            self.assertEqual((resumed["status"], calls.count("appium_gesture")), ("passed", 1))
