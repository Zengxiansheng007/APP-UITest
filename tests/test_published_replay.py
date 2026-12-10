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
            archive = invoke("app-replay", dict(identity, confirmed=True, product_dir=str(root/"product"), module="站点"))
            self.assertEqual("returned", archive["status"], archive)
            self.assertEqual(Path(archive["result"]["html"]).parent, root/"product/report/站点")
            self.assertFalse((root / "reviews.sqlite3").exists())
            (root / "sample-publication/tests/test-data.json").write_text("{}")
            self.assertEqual("invalid", invoke("app-replay", dict(identity, confirmed=True))["status"])



    def test_control_requires_intact_positive_and_keeps_independent_originals(self):
        with TemporaryDirectory() as temp, patch("subprocess.run", side_effect=AssertionError("real adb")):
            root = Path(temp)
            request = make_trial(root)
            state, _ = drive(request)
            identity = dict(root=temp, review_id=request["review_id"], version=1)
            build = dict(identity, attempt=state["attempt"])
            bindings = invoke("app-script-build", dict(build, action="inspect"))["result"]["bindings"]
            frozen = invoke("app-script-build", dict(build, action="freeze", approvals=["模拟订单核验"],
                                                      reviewed_bindings=bindings))["result"]
            script = Path(frozen["script"])
            data = script.parents[1] / "test-data.json"
            originals = script.read_bytes(), data.read_bytes()
            replay = dict(identity, confirmed=True, model_enabled=False)
            control = dict(replay, override=[1, "SIM-B999"])
            self.assertEqual("invalid", invoke("app-replay", control)["status"])
            positive = invoke("app-replay", replay)["result"]
            path = Path(positive["report"])
            raw = path.read_bytes()
            step = json.loads(raw)["steps"][0]["result"]
            scene = path.parent / step["evidence"]
            original_scene = scene.read_bytes()
            scene.write_bytes(original_scene + b" ")
            self.assertEqual("invalid", invoke("app-replay", control)["status"])
            scene.write_bytes(original_scene)
            invalid = json.loads(raw)
            invalid["steps"][0]["result"]["action_state"] = "not-sent"
            path.write_text(json.dumps(invalid), encoding="utf-8")
            self.assertEqual("invalid", invoke("app-replay", control)["status"])
            path.write_bytes(raw)
            for bad in ([1, "SIM-A001"], [1, "SIM-B999", 2, "SIM-C123"], [2, "SIM-B999"]):
                self.assertEqual("invalid", invoke("app-replay", dict(replay, override=bad))["status"])
            negative = invoke("app-replay", control)["result"]
            self.assertEqual(("failed", "detected"), (negative["status"], negative["control_outcome"]))
            negative_path = Path(negative["report"])
            report = json.loads(negative_path.read_bytes())
            self.assertNotEqual(positive["attempt"], negative["attempt"])
            self.assertEqual(path, root / report["positive_report"])
            self.assertEqual(positive["script_sha256"], negative["script_sha256"])
            self.assertFalse(report["model_enabled"])
            target = report["steps"][report["failed_step"] - 1]["result"]
            self.assertEqual(("SIM-B999", "SIM-A001"), (target["expected"], target["actual"]))
            self.assertTrue((negative_path.parent / target["evidence"]).is_file())
            self.assertNotEqual(step["evidence"], target["evidence"])
            self.assertEqual(raw, path.read_bytes())
            self.assertEqual(originals, (script.read_bytes(), data.read_bytes()))
            path.unlink()
            self.assertEqual("invalid", invoke("app-replay", control)["status"])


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
                    patch("p0.replay_ui.simpledialog.askstring", side_effect=["模拟核对订单详情原件", "SIM-B999"]), \
                    patch("p0.replay_ui.simpledialog.askinteger", return_value=1), \
                    patch("p0.replay_ui.messagebox.askyesno", return_value=True), \
                    patch("p0.replay_ui.messagebox.showerror") as errors:
                buttons["逐步复核并固化"].invoke()
                buttons["正向回放"].invoke()
                buttons["错误预期对照"].invoke()
                errors.assert_not_called()
            reports = list((root / "replays").glob("*/report.json"))
            self.assertEqual(2, len(reports))
            statuses = set()
            for report in reports:
                raw = json.loads(report.read_bytes())
                statuses.add((raw["status"], raw.get("control_outcome")))
                html = root / "sample-publication/runs" / report.parent.name / "report.html"
                self.assertIn("SIM-A001", html.read_text(encoding="utf-8"))
                if raw.get("control_outcome") == "detected":
                    self.assertIn("SIM-B999", html.read_text(encoding="utf-8"))
            self.assertEqual({("passed", None), ("failed", "detected")}, statuses)
