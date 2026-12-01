import json
import subprocess
import sys
import unittest


class PublicWorkbenchTest(unittest.TestCase):
    def test_lists_the_installed_android_entry_points_without_a_device(self):
        output = subprocess.check_output([sys.executable, "-m", "p0", "list"])
        catalog = json.loads(output)
        self.assertEqual("app-uitest", catalog["owner"])
        self.assertEqual(9, sum(key.startswith("app-") for key in catalog["entries"]))

    def test_unknown_request_never_falls_back_to_another_platform(self):
        result = subprocess.run([sys.executable, "-m", "p0", "invoke", "ui-test"], capture_output=True)
        self.assertNotEqual(0, result.returncode)
        self.assertEqual("missing", json.loads(result.stdout)["status"])
