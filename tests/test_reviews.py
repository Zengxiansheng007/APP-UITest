import tempfile
import unittest
from pathlib import Path

from p0.review import ReviewStore


def handwritten():
    return dict(title="按编号查询", role="查询员", preconditions="已登录首页",
                data={"查询编号": "A001"}, source="手写回归用例 12",
                steps=[dict(action="搜索后打开匹配编号的记录", expected="详情编号等于查询编号",
                            data_refs=["查询编号"], source="手写回归用例 12 第一步")])


class ReviewTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.store = ReviewStore(self.root)

    def test_reopen_exact_final_after_separate_rule_and_full_reviews(self):
        case = handwritten()
        key = self.store.create(case)
        with self.assertRaises(ValueError):
            self.store.finalize(key, 1)
        self.store.confirm_rules(key, 1)
        self.store.finalize(key, 1)
        saved = ReviewStore(self.root).get_final(key, 1)
        self.assertEqual((saved["case"], saved["version"], saved["state"]), (case, 1, "final"))


    def test_incomplete_rule_and_unbound_data_block_confirmation(self):
        case = handwritten()
        case["steps"][0].update(expected="待澄清", data_refs=["订单号"])
        key = self.store.create(case)
        with self.assertRaises(ValueError) as error:
            self.store.confirm_rules(key, 1)
        self.assertIn("步骤 1", str(error.exception))
        self.assertIn("成功条件", str(error.exception))
        self.assertIn("订单号", str(error.exception))


    def test_changed_expectation_requires_both_reviews_again(self):
        case = handwritten()
        key = self.store.create(case)
        self.store.confirm_rules(key, 1)
        self.store.finalize(key, 1)
        case["steps"][0]["expected"] = "详情首行显示输入编号"
        updated = self.store.revise(key, 1, case)
        self.assertEqual((updated["version"], updated["state"]), (2, "draft"))
        with self.assertRaises(ValueError):
            self.store.revise(key, 1, case)
        with self.assertRaises(ValueError):
            self.store.finalize(key, 2)
        self.store.confirm_rules(key, 2)
        self.store.finalize(key, 2)
        self.assertEqual(self.store.get_final(key, 1)["case"], handwritten())
        self.assertEqual(self.store.get_final(key, 2)["case"], case)

