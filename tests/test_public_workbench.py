import json
import subprocess
import sys
import tempfile
import unittest


class PublicWorkbenchTest(unittest.TestCase):
    def test_main_skill_routes_a_single_offline_request_and_keeps_web_separate(self):
        from p0.public import invoke
        for wording, target in (("查上次回放第 2 步的原件", "app-evidence"),
                                ("重出昨天的回放报告", "app-report"),
                                ("复核第 2 步业务断言", "app-verify"),
                                ("把手机手录转为功能测试用例", "test-case-authoring")):
            with self.subTest(wording=wording):
                response = invoke("app-uitest", {"intent": wording, "input": {}})
                self.assertEqual(target, response["entry"])
                self.assertEqual("app-uitest", response["routed_by"])
        foreign = invoke("app-uitest", {"intent": "重建执行报告", "platform": "web"})
        self.assertEqual("missing", foreign["status"])

    def test_workbench_invokes_prepare_with_a_simulated_observation(self):
        import tkinter as tk
        from tkinter import ttk
        from pathlib import Path
        from examples.prepare_simulation import make_request
        from p0.__main__ import build
        from test_review_ui import descendants

        try:
            window = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(str(exc))
        self.addCleanup(window.destroy)
        window.withdraw()
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            notebook = build(window, root)
            panel = notebook.nametowidget(notebook.tabs()[0])
            editor, output = [w for w in descendants(panel) if isinstance(w, tk.Text)]
            editor.delete("1.0", "end")
            editor.insert("1.0", json.dumps(make_request(root), ensure_ascii=False))
            next(w for w in descendants(panel) if isinstance(w, ttk.Button)
                 and w.cget("text") == "执行所选入口").invoke()
            response = json.loads(output.get("1.0", "end"))
            self.assertEqual("app-prepare", response["entry"])
            self.assertEqual("ready", response["result"]["status"])
            self.assertEqual("simulated", response["result"]["evidence_kind"])

    def test_lists_the_installed_android_entry_points_without_a_device(self):
        output = subprocess.check_output([sys.executable, "-m", "p0", "list"])
        catalog = json.loads(output)
        self.assertEqual("app-uitest", catalog["owner"])
        self.assertEqual(9, sum(key.startswith("app-") for key in catalog["entries"]))

    def test_unknown_request_never_falls_back_to_another_platform(self):
        result = subprocess.run([sys.executable, "-m", "p0", "invoke", "ui-test"], capture_output=True)
        self.assertNotEqual(0, result.returncode)
        self.assertEqual("missing", json.loads(result.stdout)["status"])
