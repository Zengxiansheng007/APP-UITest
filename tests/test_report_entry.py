import json
from pathlib import Path
import tempfile
import unittest

from p0.public import invoke


class OfflineReportTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.request = dict(root=str(self.root), kind="replay", review_id="tested", version=1)
        for attempt, expected in [("positive", "observed"), ("control", "wrong")]:
            folder = self.root / "replays" / attempt
            folder.mkdir(parents=True)
            xml = '<hierarchy><node package="app" class="Field" text="observed"/></hierarchy>'
            for name in ("before.xml", "after.xml"):
                (folder / name).write_text(xml, encoding="utf-8")
            reviewed = dict(action="<button>", expected="observed")
            report = dict(review_id="tested", version=1, case=dict(steps=[reviewed]),
                          pilot=dict(package="app", serial="sim-device", apk="fixture.apk", version="v3"),
                          script_sha256="sim-script", steps=[dict(index=1, reviewed=reviewed,
                          plan=dict(read={"class": "Field"}, attribute="text", expected=expected),
                          result=dict(before="before.xml", evidence="after.xml", actual="unconfirmed"))])
            (folder / "report.json").write_text(json.dumps(report), encoding="utf-8")

    def report(self, attempt, **changes):
        response = invoke("app-report", dict(self.request, attempt=attempt, **changes))
        self.assertEqual(response["status"], "returned", response)
        return response["result"]

    def test_rebuilds_both_from_each_original_and_preserves_attempts(self):
        originals = self.root / "replays"
        snapshot = {p: p.read_bytes() for p in originals.rglob("*") if p.is_file()}
        for attempt, status in [("positive", "passed"), ("control", "failed")]:
            report = self.report(attempt)
            self.assertEqual(report["status"], status)
            step = report["steps"][0]
            self.assertEqual(step["actual"], "observed")
            html = Path(report["html"]).read_text(encoding="utf-8")
            for field in ("sim-device", "fixture.apk", "sim-script", "v3", "observed", "&lt;button&gt;",
                          (originals / attempt / "after.xml").as_uri()):
                self.assertIn(field, html)
            self.assertEqual(report["html"], self.report(attempt)["html"])
        self.assertEqual({p: p.read_bytes() for p in originals.rglob("*") if p.is_file()}, snapshot)
        self.assertEqual(len(list(originals.iterdir())), 2)

    def test_missing_or_borrowed_original_shows_gap(self):
        folder = self.root / "replays/control"
        source = folder / "report.json"
        data = json.loads(source.read_bytes())
        data["steps"][0]["result"]["evidence"] = "../positive/after.xml"
        source.write_text(json.dumps(data), encoding="utf-8")
        (folder / "before.xml").unlink()
        report = self.report("control")
        self.assertEqual(report["status"], "pending")
        self.assertIsNone(report["steps"][0]["actual"])
        html = Path(report["html"]).read_text(encoding="utf-8")
        self.assertNotIn((folder.parent / "positive/after.xml").as_uri(), html)
        self.assertIn("缺少", html)

    def test_rejects_cross_version_and_output_under_attempts(self):
        for fields in (dict(version=2), dict(output=str(self.root / "replays/new/report.html")), dict(step=1)):
            response = invoke("app-report", dict(self.request, attempt="control", **fields))
            self.assertEqual(response["status"], "invalid", response)
