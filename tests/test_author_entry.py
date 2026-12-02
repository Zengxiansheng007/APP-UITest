import json
import tempfile
import unittest
from pathlib import Path

from p0.author_entry import run


class PublicAuthoringTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = temp.name
        fixture = Path(__file__).resolve().parents[1] / "examples/handwritten-simulated.json"
        self.case = json.loads(fixture.read_text(encoding="utf-8"))
        self.identity = dict(reviewer="模拟评审员", evidence_kind="simulated")

    def request(self, action, **fields):
        return run(dict(root=self.root, action=action, **fields))

    def test_two_simulated_confirmations_survive_reopen_and_revise(self):
        draft = self.request("create", case=self.case)
        ref = dict(id=draft["id"], version=1)
        with self.assertRaises(ValueError):
            self.request("confirm_full", **ref, **self.identity)
        rules = self.request("confirm_rules", **ref, **self.identity)
        self.assertIn("QW2026", rules["review_text"])
        self.assertIn("模拟手写材料第 2 步", rules["review_text"])
        self.request("confirm_full", **ref, **self.identity)
        final = self.request("open", **ref)
        self.assertEqual(final["state"], "final")
        self.assertEqual([c["stage"] for c in final["confirmations"]], ["rules", "full"])
        self.assertTrue(all(c["evidence_kind"] == "simulated" for c in final["confirmations"]))
        self.case["业务步骤"][1]["预期结果"] = "草稿区仅显示公开编号且发送按钮可用"
        revised = self.request("revise", case=self.case, **ref)
        self.assertEqual((revised["version"], revised["state"], revised["confirmations"]), (2, "draft", []))
        with self.assertRaises(ValueError):
            self.request("confirm_full", id=ref["id"], version=2, **self.identity)
        self.assertEqual(self.request("open", **ref), final)

    def test_attributed_binding_is_visible_in_both_reviews_and_revisions(self):
        step = self.case["业务步骤"][1]
        signal = dict(attribute="text", data_ref="公开编号", source="录入后核对记录 Q1")
        step["读值绑定"] = signal
        draft = self.request("create", case=self.case)
        ref = dict(id=draft["id"], version=1)
        full = self.request("confirm_rules", **ref, **self.identity)
        for view in (draft, full):
            for part in ("text 精确等于", "公开编号", "QW2026", "录入后核对记录 Q1"):
                self.assertIn(part, view["review_text"])
        self.request("confirm_full", **ref, **self.identity)
        signal.update(attribute="content-desc", source="辅助说明核对记录 Q2")
        revised = self.request("revise", case=self.case, **ref)
        self.assertEqual((revised["state"], revised["confirmations"]), ("draft", []))
        with self.assertRaises(ValueError):
            self.request("confirm_full", id=draft["id"], version=2, **self.identity)
        for invalid in (dict(signal, value="x"), dict(signal, attribute="unknown"),
                        dict(signal, data_ref="未知"), dict(signal, source="")):
            step["读值绑定"] = invalid
            self.assertTrue(self.request("create", case=self.case)["questions"])

    def test_conflicting_source_expectations_require_clarification_before_confirming(self):
        step = self.case["业务步骤"][1]
        step["预期依据"] = [
            {"source": "手写材料第二步", "expected": step["预期结果"]},
            {"source": "另一份规则", "expected": "消息已发送"},
        ]
        record = self.request("create", case=self.case)
        self.assertIn("另一份规则", " ".join(record["questions"]))
        with self.assertRaisesRegex(ValueError, "预期"):
            self.request("confirm_rules", id=record["id"], version=1, **self.identity)

    def test_missing_expectation_or_confirmation_identity_does_not_advance(self):
        self.case["业务步骤"][0]["预期结果"] = ""
        record = self.request("create", case=self.case)
        ref = dict(id=record["id"], version=1)
        self.assertTrue(record["questions"])
        with self.assertRaises(ValueError):
            self.request("confirm_rules", **ref, **self.identity)
        with self.assertRaises(ValueError):
            self.request("confirm_rules", **ref)
        self.assertEqual(self.request("open", **ref)["confirmations"], [])
