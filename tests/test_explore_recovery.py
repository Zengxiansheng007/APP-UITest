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
from examples.replay_device import screenshot
from p0.__main__ import main
from p0 import device
from p0.public import invoke


PNG = screenshot(False)


class ExploreRecovery(unittest.TestCase):
    def test_corrupt_or_truncated_capture_fails_before_binding(self):
        from struct import pack
        import zlib
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            request = make_request(root)
            at = PNG.index(b"IDAT")
            bad_crc = bytearray(PNG)
            bad_crc[at+5] ^= 1
            short_pixels = zlib.compress(b"\0")
            short_chunk = pack(">I", len(short_pixels)) + b"IDAT" + short_pixels
            short_chunk += pack(">I", zlib.crc32(b"IDAT" + short_pixels))
            for corrupted in (bytes(bad_crc), PNG[:-3], PNG[:at-4]+short_chunk+PNG[-12:]):
                with self.subTest(size=len(corrupted)):
                    request["observation"]["screenshot"] = corrupted
                    result = invoke("app-prepare", request)
                    self.assertEqual(result["status"], "invalid")
                    self.assertIn("PNG", result["reason"])
                    self.assertFalse((root / "pilot.json").exists())
                    self.assertFalse(list(root.rglob("start.png")))
            def broken_transport(*args):
                if args[-3:] == ("exec-out", "screencap", "-p"):
                    return PNG[:-3]
                return self.transport(*args)
            with patch("p0.device.adb", broken_transport):
                observed = invoke("app-prepare", dict(request, evidence_kind="live"))
            self.assertEqual(observed["status"], "invalid")
            self.assertIn("PNG", observed["reason"])
            self.assertFalse(list(root.rglob("start.png")))

    @staticmethod
    def transport(*args):
        if args == ("devices",):
            return b"List of devices attached\nSIM-01\tdevice\n"
        if args[:2] != ("-s", "SIM-01"):
            raise AssertionError(args)
        tail = args[2:]
        replies = {
            ("shell","dumpsys","window","windows"): b"mCurrentFocus=Window{40 u0 cn.example.orders/.Home}",
            ("shell","dumpsys","package","cn.example.orders"): b"versionName=1.0\n",
            ("shell","pm","path","cn.example.orders"): b"package:/fake/base.apk\n",
            ("shell","sha256sum","/fake/base.apk"): hashlib.sha256(b"fixture").hexdigest().encode(),
            ("exec-out","screencap","-p"): PNG,
        }
        if tail[:2] == ("exec-out","cat"):
            return '<hierarchy><node package="cn.example.orders" text="查询订单"/></hierarchy>'.encode()
        if tail[:2] in (("shell","uiautomator"), ("shell","rm")):
            return b""
        return replies[tail]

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
            request.pop("observation")
            request["evidence_kind"] = "live"
            path = root / "request.json"
            path.write_text(json.dumps(request), encoding="utf-8")
            output = io.BytesIO()
            with patch("p0.device.adb", self.transport), patch.object(sys, "argv", [
                    "p0", "invoke", "app-prepare", "--request", str(path)]), patch("sys.stdout") as console:
                console.buffer = output
                self.assertEqual(main(), 0)
            start = json.loads(output.getvalue())["result"]
            self.assert_png(start["observation"], root / "preparations" / start["attempt"])

    def test_bytes_in_exploration_start_and_interrupted_verification(self):
        with tempfile.TemporaryDirectory() as tmp:
            request = make_trial(Path(tmp))
            request["observation"] = device.observe(device.load_pilot(Path(tmp)), transport=self.transport)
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
