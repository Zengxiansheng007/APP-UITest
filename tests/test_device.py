import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from p0 import device


class PilotTest(unittest.TestCase):
    def test_reopen_binding_and_report_start_differences(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            apk = root / "demo.apk"
            apk.write_bytes(b"fixture")
            pilot = dict(serial="s", apk=str(apk), package="cn.demo", version="1",
                         activity="cn.demo.Home", start_text="查询", goal="查单",
                         role="测试员", data="A001", start_state="已登录查询页",
                         success="详情编号相符", recovery="退回查询页", mode="read")
            device.save_pilot(root, pilot)
            binding = device.load_pilot(root)
            self.assertEqual(binding["apk_sha256"], hashlib.sha256(b"fixture").hexdigest())
            page = dict(serial="s", package="cn.demo", version="1",
                        activity="cn.demo.Home", texts=["查询"], apk_sha256=binding["apk_sha256"])
            self.assertEqual(device.check_start(binding, page), [])
            page.update(version="2", texts=["详情"])
            diff = " ".join(device.check_start(binding, page))
            for term in ("1", "2", "查询"):
                self.assertIn(term, diff)
            with self.assertRaises(ValueError):
                device.save_pilot(root, {**pilot, "mode": "write"})
            self.assertEqual(device.load_pilot(root), binding)
            page.update(version="1", texts=["查询"], apk_sha256="different")
            self.assertIn("APK", " ".join(device.check_start(binding, page)))

    def test_live_page_uses_selected_device_and_filters_unavailable_devices(self):
        def command(*args):
            if args == ("devices",):
                return b"List of devices attached\ns\tdevice\no\toffline\nx\tunauthorized\n"
            self.assertEqual(args[:2], ("-s", "s"))
            tail = args[2:]
            if tail[:3] == ("shell", "dumpsys", "window"):
                return b"mCurrentFocus=Window{40 u0 cn.demo/.Home}"
            if tail == ("shell", "dumpsys", "package", "cn.demo"):
                return b" versionName=2.0\n"
            if tail[:2] == ("exec-out", "screencap"):
                return b"\x89PNG\r\n\x1a\nsample"
            if tail[:2] == ("exec-out", "cat"):
                return b'<hierarchy><node package="cn.demo" text="Home" content-desc="Search"/><node package="sys" text="Overlay"/><node package="cn.demo" visible-to-user="false" text="Hidden"/></hierarchy>'
            return b""

        with patch.object(device, "adb", command):
            self.assertEqual(device.list_devices(), ["s"])
            page = device.observe(dict(serial="s", package="cn.demo"))
        self.assertEqual((page["package"], page["activity"], page["version"]),
                         ("cn.demo", "cn.demo.Home", "2.0"))
        self.assertEqual(page["texts"], ["Home", "Search"])

    def test_prepare_install_requires_an_apk_file(self):
        with TemporaryDirectory() as tmp, patch.object(device, "adb") as adb:
            with self.assertRaises(ValueError):
                device.install_apk("s", Path(tmp))
            adb.assert_not_called()
