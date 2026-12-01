import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from p0.computer import ComputerRecording


class Screen:
    def __init__(self):
        self.calls = []

    def capture(self):
        return b"screen"

    def tap(self, x, y):
        self.calls.append((x, y))

    def input_text(self, text):
        self.calls.append(text)


class ComputerTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        (self.root / "pilot.json").write_text(json.dumps(dict(
            serial="one", goal="search", role="tester", start_state="list", data="A001"
        )), encoding="utf-8")

    def test_reopen_transcribes_only_own_actions_with_sources(self):
        screen = Screen()
        recording = ComputerRecording.start(self.root, screen)
        recording.tap(11, 15)
        recording.input_text("A001")
        recording.stop()
        self.assertEqual(screen.calls, [(11, 15), "A001"])
        opened = ComputerRecording.open(recording.folder)
        candidate = opened.transcribe({1: {"action": "选择查询框", "expected": "可输入编号"}})
        first, second = candidate["steps"]
        self.assertEqual(first["action"], "选择查询框")
        self.assertEqual(first["expected"], "可输入编号")
        event = json.loads((self.root / first["source"]).read_text(encoding="utf-8"))
        for frame in ("before", "after"):
            self.assertTrue((recording.folder / event[frame]).is_file())
        self.assertTrue(event["started"])
        self.assertEqual(second["input"], "A001")
        self.assertIn("澄清", second["gap"])
        self.assertEqual(candidate, opened.transcribe())

    def test_deleted_middle_event_does_not_shift_later_step_annotations(self):
        rec = ComputerRecording.start(self.root, Screen())
        first = rec.tap(1, 2)
        rec.missing("打开详情")
        rec.stop()
        rec.transcribe({1: {"action": "选择条目"}, 2: {"action": "打开详情"}})
        first.unlink()
        result = rec.transcribe()
        self.assertEqual(len(result["steps"]), 2)
        for step in result["steps"]:
            self.assertIn("补录", step["gap"])
        self.assertEqual(result["steps"][1]["action"], "打开详情")

