import hashlib
import struct
import unittest
from xml.etree import ElementTree as ET

from examples.replay_device import BASE_APK, PACKAGE, SimulatedAdb


class ReplayDeviceFixtureTests(unittest.TestCase):
    def setUp(self):
        self.transport = SimulatedAdb()
        self.path = "/data/local/tmp/p0-" + "0" * 32 + ".xml"

    def cmd(self, *args):
        return self.transport("-s", "SIM-01", *args)

    def dump(self):
        self.cmd("shell", "uiautomator", "dump", self.path)
        return self.cmd("exec-out", "cat", self.path)

    def test_tap_bounds_fresh_read_and_reset(self):
        before = self.dump()
        first_frame = self.cmd("exec-out", "screencap", "-p")
        self.assertEqual(first_frame[:8], b"\x89PNG\r\n\x1a\n")
        self.assertEqual(struct.unpack(">II", first_frame[16:24]), (320, 640))
        self.assertIn(b"order_SIM_A001", before)
        for point in [("15", "162"), ("304", "162"), ("160", "134"), ("160", "189")]:
            self.cmd("shell", "input", "tap", *point)
            self.assertEqual(before, self.dump())
        self.cmd("shell", "input", "tap", "160", "162")
        self.assertEqual(before, self.cmd("exec-out", "cat", self.path))
        self.assertNotEqual(first_frame, self.cmd("exec-out", "screencap", "-p"))
        for _ in range(2):
            node = ET.fromstring(self.dump()).find("node")
            self.assertEqual(node.get("resource-id"), PACKAGE + ":id/detail_number")
            self.assertEqual(node.get("text"), "SIM-A001")
        self.cmd("shell", "rm", "-f", self.path)
        with self.assertRaises(RuntimeError):
            self.cmd("exec-out", "cat", self.path)
        self.transport.reset()
        self.assertEqual(self.dump(), before)
        self.assertEqual(self.cmd("exec-out", "screencap", "-p"), first_frame)

    def test_observation_identity_and_wrong_serial(self):
        self.assertIn(b"SIM-01\tdevice", self.transport("devices"))
        self.assertIn(b"cn.example.orders/.Home", self.cmd("shell", "dumpsys", "window", "windows"))
        self.assertIn(b"versionName=1.0", self.cmd("shell", "dumpsys", "package", PACKAGE))
        self.assertEqual(self.cmd("shell", "pm", "path", PACKAGE).decode().strip(), "package:" + BASE_APK)
        self.assertEqual(self.cmd("shell", "sha256sum", BASE_APK).decode().split()[0],
                         hashlib.sha256(b"fixture").hexdigest())
        with self.assertRaisesRegex(RuntimeError, "SIM-01"):
            self.transport("-s", "SIM-02", "shell", "input", "tap", "160", "162")
        self.assertNotIn(b"detail_number", self.dump())
        with self.assertRaises(RuntimeError):
            self.cmd("shell", "input", "text", "no-focused-editor")
