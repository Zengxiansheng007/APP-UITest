import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from examples.explore_simulation import drive, make_trial
from p0.public import invoke


class PublishedReplayTests(unittest.TestCase):
    def test_publication_alone_drives_one_script_and_offline_report(self):
        with TemporaryDirectory() as temp, patch("subprocess.run", side_effect=AssertionError("real adb")):
            root = Path(temp)
            request = make_trial(root)
            state, _ = drive(request)
            (root / "reviews.sqlite3").unlink()
            identity = dict(root=temp, review_id=request["review_id"], version=1)
            build = dict(identity, attempt=state["attempt"])
            inspection = invoke("app-script-build", dict(build, action="inspect"))
            self.assertEqual("returned", inspection["status"], inspection)
            approval = dict(build, action="freeze", approvals=["模拟工程复核：订单行操作后详情编号与参数一致"],
                            reviewed_bindings=inspection["result"]["bindings"])
            self.assertEqual("invalid", invoke("app-script-build", dict(approval, reviewed_bindings={}))["status"])
            script = Path(invoke("app-script-build", approval)["result"]["script"])
            self.assertEqual(root / "sample-publication/tests/frozen/fixed.py", script)
            self.assertEqual("invalid", invoke("app-script-build", approval)["status"])
            for wrong in (dict(version=2), dict(confirmed=False), dict(model_enabled=True)):
                self.assertEqual("invalid", invoke("app-replay", dict(identity, **{"confirmed":True, **wrong}))["status"])
            answer = invoke("app-replay", dict(identity, confirmed=True))
            self.assertEqual("returned", answer["status"], answer)
            done = answer["result"]
            self.assertEqual("passed", done["status"], done)
            report = json.loads(Path(done["report"]).read_bytes())
            self.assertFalse(report["model_enabled"])
            self.assertEqual({"before","evidence"}, set(report["steps"][0]["result"]["artifact_sha256"]))
            self.assertTrue(Path(done["html"]).is_relative_to(root / "sample-publication/runs"))
            self.assertFalse((root / "reviews.sqlite3").exists())
            (root / "sample-publication/tests/test-data.json").write_text("{}")
            self.assertEqual("invalid", invoke("app-replay", dict(identity, confirmed=True))["status"])



    def test_workbench_review_then_replay_via_named_entries(self):
        import tkinter as tk
        from tkinter import ttk
        from p0.replay_ui import mount
        from test_review_ui import descendants
        try:
            window = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(str(exc))
        window.withdraw()
        self.addCleanup(window.destroy)
        with TemporaryDirectory() as temp, patch("subprocess.run", side_effect=AssertionError("real adb")):
            root = Path(temp)
            state, _ = drive(make_trial(root))
            mount(window, root)
            buttons = {item.cget("text"): item for item in descendants(window) if isinstance(item, ttk.Button)}
            with patch("p0.replay_ui.filedialog.askopenfilename", return_value=state["report"]), \
                    patch("p0.replay_ui.simpledialog.askstring", return_value="模拟核对订单详情原件"), \
                    patch("p0.replay_ui.messagebox.askyesno", return_value=True), \
                    patch("p0.replay_ui.messagebox.showerror") as errors:
                buttons["逐步复核并固化"].invoke()
                buttons["正向回放"].invoke()
                errors.assert_not_called()
            report, = (root / "replays").glob("*/report.json")
            self.assertEqual("passed", json.loads(report.read_bytes())["status"])
            self.assertTrue((root / "sample-publication/runs" / report.parent.name / "report.html").is_file())
