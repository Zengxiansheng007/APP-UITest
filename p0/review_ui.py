"""Chinese handwritten template and two explicit review screens."""
import json
from pathlib import Path
import sqlite3
import tkinter as tk
from tkinter import messagebox, ttk
from tkinter.scrolledtext import ScrolledText

from .review import ReviewStore, questions


from .review_format import STATES, TEMPLATE, render_review, translate


def mount(parent, root):
    store = ReviewStore(root)
    pane = ttk.Frame(parent)
    pane.pack(fill="both", expand=True)
    selected = None
    versions = []
    status = tk.StringVar()
    toolbar = ttk.Frame(pane)
    toolbar.pack(fill="x")
    selector = ttk.Combobox(toolbar, state="readonly", width=46)
    selector.pack(side="left", fill="x", expand=True)
    ttk.Label(pane, textvariable=status).pack(anchor="w")
    editor = ScrolledText(pane, width=65, height=16, wrap="word")
    editor.pack(fill="both", expand=True)

    def refresh():
        nonlocal versions
        versions = store.versions()
        selector["values"] = [f"{v['title']}　v{v['version']}　{STATES[v['state']]}　{v['id'][:8]}"
                              for v in versions]

    def display(record):
        nonlocal selected
        selected = record
        case = record["case"] if record else TEMPLATE
        editor.delete("1.0", "end")
        editor.insert("1.0", json.dumps(translate(case, True), indent=2, ensure_ascii=False))
        editor.edit_modified(False)
        if record:
            status.set(f"{record['id']}　v{record['version']}　{STATES[record['state']]}")
        else:
            status.set("中文手写模板　按需添加步骤，用引用数据中的名称关联测试数据。")
        refresh()
        if record:
            for index, v in enumerate(versions):
                if (v["id"], v["version"]) == (record["id"], record["version"]):
                    selector.current(index)
                    break
        else:
            selector.set("")

    def allow_replace():
        return not editor.edit_modified() or messagebox.askyesno(
            "未保存修改", "放弃编辑区中的修改？", parent=pane)

    def open_version():
        i = selector.current()
        if i >= 0 and allow_replace():
            entry = versions[i]
            display(store.get(entry["id"], entry["version"]))

    def save():
        case = translate(json.loads(editor.get("1.0", "end")), False)
        if selected is None:
            display(store.get(store.create(case)))
        elif selected["case"] != case:
            display(store.revise(selected["id"], selected["version"], case))
        return selected

    def review(full):
        record = save()
        case = record["case"]
        issues = questions(case)
        if issues:
            raise ValueError("\n".join(issues))
        state = "rules_confirmed" if full else "draft"
        if record["state"] != state:
            raise ValueError("请先确认此版本的规则，再评审全文。定稿可通过修改并保存开启新版。")
        dialog = tk.Toplevel(pane)
        dialog.title("全文评审" if full else "业务规则评审")
        dialog.transient(pane.winfo_toplevel())
        view = ScrolledText(dialog, width=75, height=24, wrap="word")
        view.pack(fill="both", expand=True)
        view.insert("1.0", render_review(case, full))
        view.configure(state="disabled")
        identity = ttk.Frame(dialog)
        identity.pack(fill="x")
        ttk.Label(identity, text="本次评审人").pack(side="left")
        reviewer = tk.StringVar()
        ttk.Entry(identity, textvariable=reviewer).pack(side="left")
        pilot_path = Path(root) / "pilot.json"
        simulated = pilot_path.is_file() and json.loads(pilot_path.read_text(encoding="utf-8")).get("evidence_kind") == "simulated"
        source_kind = tk.StringVar(value="模拟评审" if simulated else "人工评审")
        options = ("模拟评审",) if simulated else ("人工评审", "模拟评审")
        ttk.Combobox(identity, state="readonly", textvariable=source_kind, values=options, width=12).pack(side="left")

        def confirm():
            action = store.finalize if full else store.confirm_rules
            result = action(record["id"], record["version"], reviewer.get().strip(),
                            "simulated" if source_kind.get() == "模拟评审" else "human")
            dialog.destroy()
            display(result)

        ttk.Button(dialog, text="确认全文并定稿" if full else "确认业务规则",
                   command=protected(confirm)).pack()
        ttk.Button(dialog, text="返回修改", command=dialog.destroy).pack()
        dialog.grab_set()

    def protected(action):
        def run():
            try:
                action()
            except (ValueError, OSError, sqlite3.Error) as exc:
                messagebox.showerror("请核对用例", str(exc), parent=pane)
        return run

    actions = ttk.Frame(pane)
    actions.pack(fill="x")
    for container, label, action in (
            (toolbar, "打开版本", open_version),
            (toolbar, "刷新列表", refresh),
            (actions, "新建手写 P0", lambda: allow_replace() and display(None)),
            (actions, "保存草稿", save),
            (actions, "评审规则", lambda: review(False)),
            (actions, "评审全文", lambda: review(True))):
        ttk.Button(container, text=label, command=protected(action)).pack(side="left")
    display(None)
    return pane
