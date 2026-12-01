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

