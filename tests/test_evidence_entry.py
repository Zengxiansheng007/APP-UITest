import json
from pathlib import Path
import tempfile
import unittest

from p0.evidence_entry import run


class OfflineEvidenceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.folder = self.root / "replays" / "one"
        self.folder.mkdir(parents=True)
        self.request = dict(root=str(self.root), kind="replay", attempt="one", review_id="case", version=1)
        self.case = {"steps": [{"action": "observe"}] * 3}
        self.steps = []
        for index in [1, 2]:
            result = {"before": f"before-{index}.xml", "evidence": f"after-{index}.xml", "actual": str(index)}
            for key in ["before", "evidence"]:
                (self.folder / result[key]).write_text("<hierarchy/>", encoding="utf-8")
            self.steps.append({"index": index, "plan": {"expected": "1"}, "result": result})
        self.save()

    def save(self):
        self.report = self.folder / "report.json"
        self.report.write_text(json.dumps(dict(review_id="case", version=1, case=self.case,
                                                steps=self.steps)), encoding="utf-8")

    def test_two_similar_steps_and_unexecuted_tail(self):
        first, second, tail = run(self.request)["steps"]
        self.assertEqual(second["actual"], "2")
        self.assertNotEqual(first["artifacts"]["evidence"], second["artifacts"]["evidence"])
        self.assertEqual(Path(first["artifacts"]["before"]), self.folder / "before-1.xml")
        self.assertIn("result", tail["missing"])
        self.assertEqual(run(dict(self.request, step=2))["steps"], [second])
        self.assertEqual(list((self.root / "replays").iterdir()), [self.folder])

    def test_ambiguous_step_original_is_not_attributed_to_either_step(self):
        self.steps[0]["result"]["evidence"] = "after-2.xml"
        self.save()
        first, second, _ = run(self.request)["steps"]
        for item in (first, second):
            self.assertIn("evidence", item["missing"])
            self.assertIsNone(item["artifacts"]["evidence"])
            self.assertTrue(Path(item["artifacts"]["before"]).is_file())

    def test_digest_detects_replaced_step_file_and_preserves_unchanged_original(self):
        result = self.steps[0]["result"]
        result["artifact_sha256"] = run(dict(self.request, step=1))["steps"][0]["sha256"]
        self.save()
        (self.folder / result["evidence"]).write_text("<replacement/>", encoding="utf-8")
        entry = run(dict(self.request, step=1))["steps"][0]
        self.assertEqual(["evidence"], entry["changed"])
        self.assertIsNone(entry["artifacts"]["evidence"])
        self.assertTrue(Path(entry["artifacts"]["before"]).is_file())

    def test_cross_attempt_and_missing_files_preserve_recorded_value(self):
        other = self.folder.with_name("other")
        other.mkdir()
        (other / "after.xml").write_text("<hierarchy/>", encoding="utf-8")
        self.steps[0]["result"]["evidence"] = "../other/after.xml"
        (self.folder / "before-1.xml").unlink()
        self.save()
        entry = run(dict(self.request, step=1))["steps"][0]
        self.assertEqual(set(entry["missing"]), {"before", "evidence"})
        self.assertEqual(entry["actual"], "1")
        for fields in [dict(version=2), dict(review_id="other"), dict(attempt="../other"), dict(step=0)]:
            with self.assertRaises(ValueError):
                run(dict(self.request, **fields))

    def test_exploration_uses_embedded_review_and_records_source(self):
        path = self.root / "explorations" / "one"
        path.mkdir(parents=True)
        report = path / "report.json"
        report.write_text(json.dumps(dict(review=dict(id="case", version=1, case=self.case),
                                          steps=self.steps)), encoding="utf-8")
        entry = run(dict(self.request, kind="exploration", step=2))["steps"][0]
        self.assertEqual(entry["source"], str(report.resolve()) + "#/steps/1/result")
        self.assertEqual(set(entry["missing"]), {"before", "evidence"})
