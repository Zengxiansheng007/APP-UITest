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

