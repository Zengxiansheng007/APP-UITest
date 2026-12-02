"""Workbench view for comparing two transcriptions and selecting the reviewed P0."""
import json
import os
import sqlite3
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk
from tkinter.scrolledtext import ScrolledText

from .handoff import MODES, compare as compare_history
from .handoff_entry import proof_path
from .public import invoke
from .review import ReviewStore

LABEL = {"computer": "电脑操控", "finger": "手机手点", "action": "业务动作", "input": "实际输入",
         "business_data": "引用或选中数据", "expected": "预期", "signal": "读值绑定"}


def mount(parent, root):
    root = Path(root).resolve()
    pane = ttk.Frame(parent)
    pane.pack(fill="both", expand=True)
    store = ReviewStore(root)
    selectors = {}
    report = None
    status = tk.StringVar()
    final_records = []
    for mode in MODES:
        row = ttk.Frame(pane)
        row.pack(fill="x")
        ttk.Label(row, text=LABEL[mode]).pack(side="left")
        selectors[mode] = ttk.Combobox(row, state="readonly")
        selectors[mode].pack(side="left", expand=True, fill="x")
    bar = ttk.Frame(pane)
    bar.pack(fill="x")
    output = ScrolledText(pane, wrap="word", height=14)
    output.pack(fill="both", expand=True)
    trace_row = ttk.Frame(pane)
    trace_row.pack(fill="x")
    trace = ttk.Combobox(trace_row, state="readonly")
    trace.pack(side="left", expand=True, fill="x")
    ttk.Label(pane, text="逐步澄清业务规则（step_rules JSON，可留空）").pack(anchor="w")
    rule_text = tk.StringVar()
    ttk.Entry(pane, textvariable=rule_text).pack(fill="x")
    ttk.Label(pane, text="逐步记录差异的裁决理由。现场证据缺失时请补录。").pack(anchor="w")
    decisions = ScrolledText(pane, height=4)
    decisions.pack(fill="x")
    review_row = ttk.Frame(pane)
    review_row.pack(fill="x")
    ttk.Label(review_row, text="采用候选").pack(side="left")
    selected = ttk.Combobox(review_row, values=[LABEL[m] for m in MODES], state="readonly", width=12)
    selected.pack(side="left")
    final_row = ttk.Frame(pane)
    final_row.pack(fill="x")
    finals = ttk.Combobox(final_row, state="readonly")
    finals.pack(side="left", fill="x", expand=True)
    location = ttk.Frame(pane)
    location.pack(fill="x")
    business = tk.StringVar()
    assets = tk.StringVar(value="D:/APP-UITest")
    if (root / "pilot.json").exists():
        if json.loads((root / "pilot.json").read_text("utf-8")).get("evidence_kind") == "simulated":
            assets.set(str(root / "simulation-assets"))
    ttk.Label(location, text="业务目录（项目组/产品/系统/模块/功能）").pack(side="left")
    ttk.Entry(location, textvariable=business).pack(side="left", expand=True, fill="x")
    ttk.Label(location, text="资产根目录").pack(side="left")
    ttk.Entry(location, textvariable=assets).pack(side="left", expand=True, fill="x")
    branch_id = tk.StringVar(value="main")
    ttk.Label(location, text="业务分支").pack(side="left")
    ttk.Entry(location, textvariable=branch_id, width=12).pack(side="left")
    revision_reason = tk.StringVar()
    ttk.Label(location, text="数据修订理由").pack(side="left")
    ttk.Entry(location, textvariable=revision_reason).pack(side="left")
    ttk.Label(pane, textvariable=status).pack(anchor="w")

    def refresh():
        nonlocal final_records
        for mode, selector in selectors.items():
            selector["values"] = sorted(p.relative_to(root / "recordings").as_posix()
                                        for p in (root / "recordings").glob("*/candidate*.json")
                                        if (p.parent.name.startswith("computer-")) == (mode == "computer"))
        final_records = [v for v in store.versions() if v["state"] == "final"
                         and proof_path(root, v["id"], v["version"]).is_file()]
        finals["values"] = [f"{v['title']}　v{v['version']}　{v['id']}" for v in final_records]
        finals.set("")
        if (root / "handoff.json").is_file():
            packet = json.loads((root / "handoff.json").read_text(encoding="utf-8"))
            status.set(f"本试点已交接 {packet['review_id']}　v{packet['version']}")

    def paths():
        if any(not w.get() for w in selectors.values()):
            raise ValueError("请各选一份录制候选")
        return [root / "recordings" / selectors[mode].get() for mode in MODES]

    def call(action, **params):
        response = invoke("app-handoff", dict(root=str(root), action=action, **params))
        if response["status"] != "returned":
            raise ValueError(response["reason"])
        return response["result"]

    def candidates():
        pc, phone = paths()
        params = dict(computer_candidate=str(pc), finger_candidate=str(phone),
                      step_rules=json.loads(rule_text.get() or "{}"))
        if json.loads(phone.read_text(encoding="utf-8")).get("functional_case"):
            params["functional_view"] = True
        return params

    def comparisons():
        pc, phone = paths()
        if (phone.parent / "recording.json").is_file():
            return compare_history(root, pc, phone)
        return call("compare", **candidates())

    def show():
        nonlocal report
        report = comparisons()
        lines, traces, notes = [], [], {}
        for row in report["rows"]:
            fields = "、".join(LABEL[k] for k in row["differences"]) or "无"
            lines.append(f"步骤 {row['step']}　差异：{fields}")
            if row["differences"]:
                notes[str(row["step"])] = ""
            for mode in MODES:
                step = row[mode]
                if step is None:
                    lines.append(LABEL[mode] + "：无对应步骤")
                    continue
                lines.append(f"{LABEL[mode]}　{step['action']}　输入：{step['input']}　预期：{step['expected']}")
                if "signal" in step:
                    lines.append("读值绑定：" + json.dumps(step["signal"], ensure_ascii=False))
                if "input_after" in step:
                    lines.append(f"输入后完整值：{step['input_after']}")
                if "business_data" in step:
                    lines.append("引用或选中数据：" + "，".join(f"{k}={v}" for k,v in step["business_data"].items()))
                lines.append(f"来源：{step['source']}　{step['gap'] or ''}")
                traces.extend(step["traces"])
            lines.append("")
        for mode in MODES:
            for question in report["sources"][mode].get("questions", []):
                lines.append(f"{LABEL[mode]}待澄清：{question}")
        output.configure(state="normal")
        output.delete("1.0", "end")
        output.insert("1.0", "\n".join(lines))
        output.configure(state="disabled")
        trace["values"] = traces
        trace.set(traces[0] if traces else "")
        decisions.delete("1.0", "end")
        decisions.insert("1.0", json.dumps(notes, ensure_ascii=False, indent=2))

    def create():
        if report is None or report != comparisons():
            raise ValueError("请先逐项对照当前候选")
        if selected.current() < 0:
            raise ValueError("请选择采用哪份候选")
        notes = json.loads(decisions.get("1.0", "end"))
        if not isinstance(notes, dict):
            raise ValueError("请按步骤编号填写差异裁决")
        if "touch" not in report["sources"]["finger"]:
            raise ValueError("旧版画面录制可查阅。新交接需要手机视频及触点原件")
        record = call("begin_review", **candidates(), selected=MODES[selected.current()], decisions=notes,
                      revision_reason=revision_reason.get())
        status.set(f"请到「规则与全文评审」刷新并打开 {record['id']}　v{record['version']}")

    def send():
        if finals.current() < 0:
            raise ValueError("请刷新并选择完成两次评审的对照版本")
        rec = final_records[finals.current()]
        call("publish", id=rec["id"], version=rec["version"], asset_root=assets.get(),
             branch=business.get().split("/"), branch_id=branch_id.get())
        refresh()

    def open_source():
        if not trace.get():
            raise ValueError("请先选择录制现场")
        path = (root / trace.get()).resolve()
        if not path.is_relative_to(root / "recordings") or path.suffix not in {".json", ".png", ".mp4"}:
            raise ValueError("现场来源无效")
        os.startfile(path)

    def button(frame, label, fn):
        def click():
            try:
                fn()
            except (ValueError, OSError, sqlite3.Error, KeyError, TypeError) as exc:
                messagebox.showerror("请核对候选", str(exc), parent=pane)
        ttk.Button(frame, text=label, command=click).pack(side="left")

    button(bar, "刷新候选和定稿", refresh)
    button(bar, "逐项对照", show)
    button(trace_row, "打开录制现场", open_source)
    button(review_row, "将选定候选送评", create)
    button(final_row, "交接唯一定稿", send)
    button(final_row, "打开同版中文用例", lambda: os.startfile(Path(call("open")["branch"]) / "human/human-view.md"))
    refresh()
    return pane
