import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from p0.finger import start, stop, reopen, annotate


class FingerCapture(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.pilot = self.root / "pilot.json"
        self.pilot.write_text(json.dumps(dict(serial="phone", goal="查询编号", role="测试员",
                                              start_state="列表", data="A001")), encoding="utf-8")

    @patch("p0.finger.adb", return_value=b"\x89PNG\r\n\x1a\n" + b"screen")
    def test_reopen_and_transcribe_own_phone_frames(self, adb):
        binding = hashlib.sha256(self.pilot.read_bytes()).hexdigest()
        session = start(self.root)
        self.pilot.write_text("{}", encoding="utf-8")
        path = stop(session)
        frames = reopen(path)["frames"]
        self.assertGreaterEqual(len(frames), 2)
        self.assertTrue(all((path / frame["file"]).is_file() for frame in frames))
        self.assertEqual(adb.call_args.args, ("-s", "phone", "exec-out", "screencap", "-p"))
        chosen = [frames[0]["file"], frames[-1]["file"]]
        candidate = annotate(path, [dict(action="查询编号", input="A001", expected="显示详情", frames=chosen)])
        self.assertEqual(candidate["pilot_sha256"], binding)
        self.assertEqual(candidate["case"]["role"], "测试员")
        self.assertIn(chosen[0], candidate["steps"][0]["source"])
        self.assertEqual(candidate["case"]["steps"][0]["expected"], "显示详情")
        self.assertEqual(candidate, json.loads((path / "candidate.json").read_text(encoding="utf-8")))

    @patch("p0.finger.adb", return_value=b"\x89PNG\r\n\x1a\n" + b"screen")
    def test_workbench_gap_and_rule_questions_survive_reopen(self, adb):
        import tkinter as tk
        from tkinter import ttk
        from p0.finger_ui import mount
        from test_review_ui import click, descendants
        try:
            app = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(str(exc))
        self.addCleanup(app.destroy)
        app.withdraw()
        panel = mount(app, self.root)
        path = stop(start(self.root))
        with patch("p0.finger_ui.filedialog.askopenfilename", return_value=str(path / "recording.json")):
            click(panel, "打开历史画面录制")
        entry = [w for w in descendants(panel) if isinstance(w, ttk.Entry)][1]
        entry.insert(0, "打开详情")
        click(panel, "添加步骤")
        candidate = json.loads((path / "candidate.json").read_text(encoding="utf-8"))
        self.assertTrue(candidate["steps"][0]["gap"])
        self.assertIn("补录", candidate["questions"][0])
        self.assertIn("待澄清", candidate["questions"][1])
        with patch("p0.finger_ui.filedialog.askopenfilename", return_value=str(path / "recording.json")):
            click(panel, "打开历史画面录制")
        entries = [widget for widget in descendants(panel) if isinstance(widget, tk.Listbox)]
        self.assertIn("打开详情", entries[1].get(0))
        self.assertIn("补录", entries[1].get(0))
        other = stop(start(self.root))
        with self.assertRaises(ValueError):
            annotate(other, [dict(action="打开详情", frames=[reopen(path)["frames"][0]["file"]])])
