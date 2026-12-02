import tempfile
import unittest
import json
from pathlib import Path
from unittest.mock import patch

from examples.pilot_simulation import Pilot
from p0.public import invoke
from p0.publication import read_active
from p0.record_entry import decoder


class PublicHandoff(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=".")
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name).resolve()
        pilot = Pilot(self.directory / "pilot", decoder({}))
        computer, _, finger = pilot.capture()
        handset = pilot.call("test-case-authoring", action="transcribe", branch="android-appium",
                             mode="finger", video=finger["video"], touch=finger["touch"])
        self.root = pilot.root
        self.files = dict(computer_candidate=str(self.root / computer["recording"] / "candidate.json"),
                          finger_candidate=handset["candidate_paths"][0])
        self.options = dict(asset_root=str(self.directory / "assets"), branch=["组","产品","系统","模块","功能"])
        self.touch = Path(finger["touch"])

    def call(self, name, **request):
        return invoke(name, dict(root=str(self.root), **request))

    def test_two_candidates_to_one_checked_release(self):
        report = self.call("app-handoff", action="compare", **self.files)
        self.assertEqual("returned", report["status"], report)
        row = report["result"]["rows"][0]
        self.assertNotIn("input", row["differences"])
        for mode in ("finger","computer"):
            self.assertEqual("", row[mode]["input"])
            self.assertEqual({"试点数据":"SIM-A001"}, row[mode]["business_data"])
        create = self.call("app-handoff", action="begin_review", **self.files, selected="finger", decisions={})
        self.assertEqual("invalid", create["status"])
        create = self.call("app-handoff", action="begin_review", **self.files, selected="finger", decisions={"1":"按订单编号选行"})
        key = create["result"]["id"]
        publish = dict(action="publish", id=key, version=1, **self.options)
        self.call("test-case-authoring", action="confirm_rules", id=key, version=1, reviewer="规则样本", evidence_kind="simulated")
        self.assertEqual("invalid", self.call("app-handoff", **publish)["status"])
        self.call("test-case-authoring", action="confirm_full", id=key, version=1, reviewer="全文样本", evidence_kind="simulated")
        receipt = self.call("app-handoff", **publish)
        self.assertEqual("returned", receipt["status"], receipt)
        self.assertEqual(receipt, self.call("app-handoff", **publish))
        release = read_active(self.root)
        self.assertEqual(key, release["source"]["case_id"])
        self.assertEqual("SIM-A001", release["data"]["parameters"]["试点数据"])
        self.assertEqual(Path(self.options["asset_root"]).joinpath(*self.options["branch"], "cases", key, "branches", "main"), Path(release["branch"]))
        self.assertIn("T0002", release["source"]["steps"][0]["evidence"][0])

    def review(self, key, version, kind="simulated"):
        for stage in ("confirm_rules", "confirm_full"):
            response = self.call("test-case-authoring", action=stage, id=key, version=version,
                                 reviewer="核验样本", evidence_kind=kind)
            self.assertEqual("returned", response["status"], response)

    def begin(self, **kwargs):
        reply = self.call("app-handoff", action="begin_review", **self.files, selected="finger",
                          decisions={"1": "按订单编号选择目标"}, **kwargs)
        self.assertEqual("returned", reply["status"], reply)
        return reply["result"]["id"], reply["result"]["version"]

    def test_revised_data_retains_id_and_interrupted_pointer_can_resume(self):
        from p0.computer import write
        key, version = self.begin()
        self.review(key, version)
        def publish(version):
            return self.call("app-handoff", action="publish", id=key, version=version, **self.options)
        old = publish(1)["result"]
        # Change the dedicated reviewed business data and keep its source recording for provenance.
        revised = dict(old["case"], data={"试点数据":"SIM-A002"})
        revised["steps"] = [dict(revised["steps"][0], action="点按 SIM-A002",
                                expected="详情显示 SIM-A002", expected_sources=[])]
        self.call("test-case-authoring", action="revise", id=key, version=1, case=revised)
        self.assertEqual((key, 2), self.begin(revision_reason="新版验证第二条合法订单"))
        self.review(key, 2)
        def interrupt(path, value):
            if path == self.root / "handoff.json":
                raise OSError("模拟中断")
            write(path, value)
        with patch("p0.handoff_entry.write", side_effect=interrupt):
            self.assertEqual("invalid", publish(2)["status"])
        self.assertEqual(1, read_active(self.root)["handoff"]["version"])
        self.assertEqual("returned", publish(2)["status"])
        release = read_active(self.root)
        self.assertEqual("SIM-A002", release["data"]["parameters"]["试点数据"])
        branch = Path(release["branch"])
        history = branch.parent.parent / "history/main/v1"
        self.assertEqual("superseded", json.loads((history / "release.json").read_text("utf-8"))["state"])
        self.assertEqual("SIM-A001", json.loads((history / "tests/test-data.json").read_text("utf-8"))["parameters"]["试点数据"])
        self.assertEqual(1, json.loads((history / "handoff.json").read_text("utf-8"))["version"])

    def test_reject_mixed_evidence_and_changed_original(self):
        key, version = self.begin()
        self.review(key, version, "human")
        error = self.call("app-handoff", action="publish", id=key, version=version, **self.options)
        self.assertIn("确认来源", error["reason"])
        self.touch.write_bytes(self.touch.read_bytes() + b" ")
        error = self.call("app-handoff", action="compare", **self.files)
        self.assertIn("摘要", error["reason"])
        self.assertFalse((self.root / "handoff.json").exists())

    def test_forged_time_range_cannot_match_the_original_contact(self):
        path = Path(self.files["finger_candidate"])
        item = json.loads(path.read_text("utf-8"))
        step = item["steps"][0]
        step["video_interval_ms"] = [15, 26]
        step["source"] = step["source"].replace("2700–2761", "15–26")
        item["case"]["steps"][0]["source"] = step["source"]
        path.write_text(json.dumps(item), encoding="utf-8")
        reply = self.call("app-handoff", action="compare", **self.files)
        self.assertIn("原始触点", reply["reason"])

    def test_candidate_frame_must_match_decoded_presentation_time(self):
        key, version = self.begin()
        self.review(key, version)
        path = Path(self.files["finger_candidate"])
        item = json.loads(path.read_text("utf-8"))
        for invalid_frame in (99999, 1):
            item["alignment"]["checks"][0]["frame"] = invalid_frame
            path.write_text(json.dumps(item), encoding="utf-8")
            for request in (dict(action="compare", **self.files),
                            dict(action="begin_review", selected="finger", decisions={"1":"业务裁决"}, **self.files),
                            dict(action="publish", id=key, version=version, **self.options)):
                result = self.call("app-handoff", **request)
                self.assertEqual("invalid", result["status"])
                self.assertIn("原视频帧", result["reason"])

    def test_absent_independent_contact_check_blocks_release(self):
        key, version = self.begin()
        self.review(key, version)
        path = Path(self.files["finger_candidate"])
        item = json.loads(path.read_text("utf-8"))
        del item["alignment"]
        path.write_text(json.dumps(item), encoding="utf-8")
        reply = self.call("app-handoff", action="publish", id=key, version=version, **self.options)
        self.assertIn("缺少独立", reply["reason"])
        self.assertFalse((self.root / "handoff.json").exists())
        before = path.read_bytes()
        recovered = self.call("app-handoff", action="compare", verify_existing=True, **self.files)
        self.assertTrue(recovered["result"]["sources"]["finger"]["rechecked_alignment"]["verified"])
        self.assertEqual(before, path.read_bytes())

    def test_workbench_opens_both_current_candidates_and_sends_to_shared_review(self):
        import tkinter as tk
        from tkinter import ttk
        from p0.handoff_ui import mount
        from p0.review import ReviewStore
        from test_review_ui import click, descendants
        try:
            window = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(str(exc))
        self.addCleanup(window.destroy)
        window.withdraw()
        panel = mount(window, self.root)
        selectors = [w for w in descendants(panel) if isinstance(w, ttk.Combobox)]
        for selector in selectors[:2]:
            selector.current(0)
        click(panel, "逐项对照")
        output, decisions = [w for w in descendants(panel) if isinstance(w, tk.Text)]
        self.assertIn("T0002", output.get("1.0", "end"))
        self.assertIn("SIM-A001", output.get("1.0", "end"))
        decisions.delete("1.0", "end")
        decisions.insert("1.0", '{"1":"按业务编号选择目标"}')
        selectors[3].current(1)
        click(panel, "将选定候选送评")
        self.assertEqual("draft", ReviewStore(self.root).versions()[0]["state"])
