"""Chinese handwritten template and two explicit review screens."""
import json
import sqlite3
import tkinter as tk
from tkinter import messagebox, ttk
from tkinter.scrolledtext import ScrolledText

from .review import ReviewStore, questions


FIELDS = dict(title="用例标题", role="角色", preconditions="前置条件", data="测试数据",
              source="材料来源", steps="业务步骤")
STEP_FIELDS = dict(action="业务操作", expected="预期结果", source="步骤来源", data_refs="引用数据")
STATES = dict(draft="待确认规则", rules_confirmed="待评审全文", final="已定稿")
TEMPLATE = dict(title="", role="", preconditions="", data={}, source="手写材料",
                steps=[dict(action="", expected="", source="手写材料第 1 步", data_refs=[])])


def translate(case, to_chinese):
    fields, steps = FIELDS, STEP_FIELDS
    if not to_chinese:
        fields = {value: key for key, value in fields.items()}
        steps = {value: key for key, value in steps.items()}
    if not isinstance(case, dict):
        raise ValueError("请按中文模板填写用例对象")
    result = {fields.get(k, k): v for k, v in case.items()}
    name = "业务步骤" if to_chinese else "steps"
    if not isinstance(result.get(name), list) or not all(isinstance(s, dict) for s in result[name]):
        raise ValueError("业务步骤应是模板中的步骤列表")
    result[name] = [{steps.get(k, k): v for k, v in step.items()} for step in result[name]]
    return result


def render_review(case, full):
    lines = [case["title"]]
    if full:
        lines.extend((f"角色　{case['role']}", f"前置条件　{case['preconditions']}",
                      f"材料来源　{case['source']}", "测试数据"))
        lines.extend(f"  {k} = {v}" for k, v in case["data"].items())
    for index, step in enumerate(case["steps"], 1):
        lines.extend(("", f"步骤 {index}　{step['action']}", f"成功条件　{step['expected']}"))
        for ref in step["data_refs"]:
            lines.append(f"引用数据　{ref} = {case['data'][ref]}")
        if full:
            lines.append(f"步骤来源　{step['source']}")
    return "\n".join(lines)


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

        def confirm():
            action = store.finalize if full else store.confirm_rules
            result = action(record["id"], record["version"])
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

