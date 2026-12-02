import json
from pathlib import Path
import tempfile
import unittest

from p0.public import invoke


class IndependentVerificationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.folder = root / "replays" / "one"
        self.folder.mkdir(parents=True)
        self.request = dict(root=str(root), kind="replay", attempt="one", review_id="case", version=1, step=1)
        self.plan = dict(read={"class": "Field"}, attribute="text", expected="right")
        self.result = dict(actual="report-only", before="before.xml", evidence="after.xml", action_state="sent")
        self.reviewed = dict(expected="Field displays right")
        self.report = dict(review_id="case", version=1, pilot={"package": "app"}, case={"steps": [self.reviewed]},
                           steps=[dict(index=1, reviewed=self.reviewed, plan=self.plan, result=self.result)])
        self.xml = '<hierarchy><node package="app" class="Field" text="right"/></hierarchy>'
        (self.folder / "before.xml").write_text(self.xml, encoding="utf-8")
        self.after = self.folder / "after.xml"
        self.after.write_text(self.xml, encoding="utf-8")

    def verify(self, **kwargs):
        (self.folder / "report.json").write_text(json.dumps(self.report), encoding="utf-8")
        response = invoke("app-verify", dict(self.request, **kwargs))
        self.assertEqual(response["status"], "returned", response)
        return response["result"]

    def test_reads_after_xml_and_compares_selected_expectation(self):
        for expected, status in [("right", "passed"), ("wrong", "failed")]:
            verdict = self.verify(expected=expected)
            self.assertEqual((verdict["status"], verdict["expected"], verdict["actual"]), (status, expected, "right"))
            self.assertEqual(Path(verdict["source"]), self.after)
        self.assertEqual(self.verify()["status"], "passed")

    def test_unknown_or_nonindependent_signal_is_pending(self):
        for xml in ("<broken", self.xml.replace('text="right"', ""),
                    self.xml.replace('class="Field"', 'class="Field" password="true"'),
                    self.xml.replace('package="app"', 'package="other"'),
                    self.xml.replace("</hierarchy>", '<node package="app" class="Field" text="other"/></hierarchy>')):
            with self.subTest(xml=xml):
                self.after.write_text(xml, encoding="utf-8")
                result = self.verify()
                self.assertEqual((result["status"], result["actual"]), ("pending", None))
                self.assertTrue(result["reason"])
        self.after.unlink()
        self.assertEqual(self.verify()["status"], "pending")
        self.result["evidence"] = self.result["before"]
        self.assertEqual(self.verify()["status"], "pending")

    def test_refuses_wrong_identity_and_cross_attempt_xml(self):
        other = self.folder.with_name("two")
        other.mkdir()
        (other / "after.xml").write_text(self.xml, encoding="utf-8")
        self.result["evidence"] = "../two/after.xml"
        result = self.verify()
        self.assertEqual((result["status"], result["source"]), ("pending", None))
        for scope in (dict(version=2), dict(review_id="other"), dict(attempt="two"), dict(step=2)):
            self.assertEqual(invoke("app-verify", dict(self.request, **scope))["status"], "invalid")

    def test_rejects_assertion_attribute_as_selector_and_unconfirmed_action(self):
        self.plan["read"]["text"] = "right"
        self.assertEqual(self.verify()["status"], "pending")
        del self.plan["read"]["text"]
        self.result["action_state"] = "uncertain"
        self.assertEqual(self.verify()["status"], "pending")
