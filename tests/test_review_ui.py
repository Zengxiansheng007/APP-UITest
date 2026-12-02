import json
import tempfile
import tkinter as tk
import unittest
from pathlib import Path
from tkinter import ttk

from p0.review import ReviewStore
from p0.review_ui import mount


def descendants(parent):
    for child in parent.winfo_children():
        yield child
        yield from descendants(child)


def click(parent, label):
    next(w for w in descendants(parent)
         if isinstance(w, ttk.Button) and w.cget("text") == label).invoke()


class HandwrittenWorkbenchTests(unittest.TestCase):
    def test_review_and_reopen_from_chinese_template(self):
        try:
            app = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(str(exc))
        self.addCleanup(app.destroy)
        app.withdraw()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pane = mount(app, root)
            editor = next(w for w in descendants(pane) if isinstance(w, tk.Text))
            case = json.loads(editor.get("1.0", "end"))
            case.update(用例标题="按编号查看详情", 角色="查询员", 前置条件="已在首页",
                        测试数据={"查询编号": "A001"}, 材料来源="手写演示")
            case["业务步骤"][0].update(业务操作="搜索并打开匹配编号", 预期结果="详情编号等于查询编号",
                                    引用数据=["查询编号"])
            editor.delete("1.0", "end")
            editor.insert("1.0", json.dumps(case, ensure_ascii=False))
            for review, confirm in (("评审规则", "确认业务规则"), ("评审全文", "确认全文并定稿")):
                click(pane, review)
                dialog = next(w for w in descendants(pane) if isinstance(w, tk.Toplevel))
                text = next(w for w in descendants(dialog) if isinstance(w, tk.Text)).get("1.0", "end")
                self.assertIn("查询编号 = A001", text)
                reviewer = next(w for w in descendants(dialog) if type(w) is ttk.Entry)
                reviewer.insert(0, "工作台模拟评审员")
                next(w for w in descendants(dialog) if isinstance(w, ttk.Combobox)).set("模拟评审")
                click(dialog, confirm)
            click(pane, "新建手写 P0")
            selector = next(w for w in descendants(pane) if isinstance(w, ttk.Combobox))
            selector.current(0)
            click(pane, "打开版本")
            self.assertEqual(json.loads(editor.get("1.0", "end")), case)
            store = ReviewStore(root)
            ver = store.versions()[0]
            self.assertEqual(ver["state"], "final")
            self.assertEqual(["simulated", "simulated"], [c["evidence_kind"] for c in store.confirmations(ver["id"], 1)])
