import tempfile
import unittest
from pathlib import Path

from p0.explore import run_step


class CapturedDevice:
    package = "test.app"

    def __init__(self, values):
        self.values = iter(values)
        self.taps = []

    def snapshot(self):
        value = next(self.values)
        return (f'<hierarchy><node package="test.app" resource-id="draft" text="{value}" '
                'bounds="[20,30][100,90]" focused="true" /></hierarchy>').encode()

    def tap(self, x, y):
        self.taps.append((x, y))


def draft_plan():
    return dict(action="tap", target={"resource-id": "draft"}, read={"resource-id": "draft"},
                expected="QW2026", attribute="text", timeout_s=0, on_timeout="failed")


class ExplorationTest(unittest.TestCase):
    def test_reads_after_action_and_preserves_actual_difference(self):
        with tempfile.TemporaryDirectory() as directory:
            device = CapturedDevice(["previous", "other"])
            result = run_step(device, draft_plan(), Path(directory))
            self.assertEqual([(60, 60)], device.taps)
            self.assertEqual(("failed", "other"), (result["status"], result["actual"]))
            self.assertIn('text="other"', (Path(directory) / result["evidence"]).read_text())

    def test_zero_wait_obeys_timeout_rule(self):
        with tempfile.TemporaryDirectory() as folder:
            result = run_step(CapturedDevice(["before", "other"]), dict(draft_plan(), on_timeout="pending"), folder)
            self.assertEqual("pending", result["status"])

    def test_input_accepts_computer_recording_alphabet(self):
        from unittest.mock import patch
        from p0.explore import AndroidDevice, validate
        import shlex
        value = "sample #1 ($5) 'a'"
        validate(dict(draft_plan(), action="input", value=value))
        driver = AndroidDevice(dict(serial="s", package="test.app"))
        with patch.object(driver, "command") as command:
            driver.input(value)
            command.assert_called_once_with("shell", "input", "text", shlex.quote(value.replace(" ", "%s")))
