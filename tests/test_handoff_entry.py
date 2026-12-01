import tempfile
import unittest
from pathlib import Path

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
        self.assertIn("input", report["result"]["rows"][0]["differences"])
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
