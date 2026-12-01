"""Engineering review, positive replay and evidence inspection in the workbench."""
import json
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk
from tkinter.scrolledtext import ScrolledText

from .public import invoke
from .publication import read_active
from .replay import load


def mount(parent, root):
    root = Path(root).resolve()
    bar = ttk.Frame(parent)
    bar.pack(fill="x")
    viewer = ScrolledText(parent, wrap="word")
    viewer.pack(fill="both", expand=True)

    def show(content):
        viewer.delete("1.0", "end")
        viewer.insert("1.0", content if isinstance(content, str) else
                      json.dumps(content, ensure_ascii=False, indent=2))
        viewer.update_idletasks()

    def choose(folder, types):
        return filedialog.askopenfilename(parent=parent, initialdir=root / folder,
                                          filetypes=types)

    def open_record(folder):
        path = choose(folder, [("步骤报告与现场树", "*.json *.xml")])
        if path:
            show(Path(path).read_text(encoding="utf-8"))

    def call(entry, **body):
        handoff = read_active(root)["handoff"]
        reply = invoke(entry, dict(root=str(root), review_id=handoff["review_id"], version=handoff["version"], **body))
        if reply["status"] != "returned":
            raise ValueError(reply["reason"])
        return reply["result"]

    def script_path():
        legacy = root / "frozen/fixed.py"
        if legacy.is_file():
            return legacy
        return Path(read_active(root)["branch"]) / "tests/frozen/fixed.py"

    def author():
        path = choose("explorations", [("探索报告", "report.json")])
        if not path:
            return
        attempt = Path(path).parent.name
        if Path(path).resolve() != root / "explorations" / attempt / "report.json":
            raise ValueError("请选择本试点的探索报告")
        trace = call("app-script-build", action="inspect", attempt=attempt)
        notes = []
        for step in trace["steps"]:
            show(step)
            result = step["result"]
            summary = (f"操作：{step['reviewed']['action']}\n业务预期：{step['reviewed']['expected']}\n"
                       f"计划：{step['plan']['action']} / {step['plan']['target']}\n"
                       f"等待：{step['plan']['timeout_s']} 秒 / {step['plan']['on_timeout']}\n"
                       f"对象：{step['plan']['read']} 属性：{step['plan']['attribute']}\n"
                       f"预期：{result['expected']} / 实际：{result['actual']}\n"
                       f"操作前：{result['before']}\n比较现场：{result['evidence']}\n\n"
                       "记录此动作与读值如何证明业务预期；证据不足请取消并返回探索。")
            note = simpledialog.askstring(f"工程师复核 · 第 {step['index']} 步", summary, parent=parent)
            if not note:
                return
            notes.append(note)
        built = call("app-script-build", action="freeze", attempt=attempt, approvals=notes, reviewed_bindings=trace["bindings"])
        script = Path(built["script"])
        show(f"固定脚本：{script}\n调试命令：python -m pdb \"{script}\" --confirm-start\n\n"
             + script.read_text(encoding="utf-8"))

    def run(override=None):
        pilot = load(root / "pilot.json")
        if messagebox.askyesno("错误预期对照" if override else "独立正向回放",
                f"恢复办法：{pilot['recovery']}\n起点：{pilot['start_state']}\n"
                f"角色：{pilot['role']}\n数据：{pilot['data']}\n\n确认已恢复并核对上述条件？",
                parent=parent):
            result = call("app-replay", confirmed=True, override=override)
            show(str(result["html"]) + "\n\n" + Path(result["report"]).read_text(encoding="utf-8"))

    def negative():
        manifest = load(script_path().with_name("manifest.json"))
        steps = load(root / manifest["exploration"])["steps"]
        number = simpledialog.askinteger("错误预期对照", "覆盖第几步的预期？", parent=parent,
                                         minvalue=1, maxvalue=len(steps))
        if number is None:
            return
        original = steps[number - 1]["plan"]["expected"]
        expected = simpledialog.askstring("错误预期对照",
                                          f"第 {number} 步原预期：{original}\n输入本次对照的错误预期",
                                          parent=parent)
        if expected is not None:
            run((number, expected))

    def button(title, action):
        def invoke():
            try:
                action()
            except Exception as exc:
                messagebox.showerror(title, str(exc), parent=parent)
        ttk.Button(bar, text=title, command=invoke).pack(side="left")

    button("打开探索记录", lambda: open_record("explorations"))
    button("逐步复核并固化", author)
    button("查看固定脚本", lambda: show(script_path().read_text(encoding="utf-8")))
    button("正向回放", run)
    button("错误预期对照", negative)
    button("打开回放报告", lambda: open_record("replays"))
    return bar
