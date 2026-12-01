"""Local workbench tab for driving the device and reviewing its event frames."""
import math
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk

from .computer import ComputerRecording, read


def mount(parent, root):
    root = Path(root)
    state = {"recording": None, "scale": 1}
    toolbar = ttk.Frame(parent)
    toolbar.pack(fill="x")
    body = ttk.Frame(parent)
    body.pack(fill="both", expand=True)
    preview = tk.Label(body, text="开始录制后在真机画面上点按", anchor="nw", bd=0)
    preview.pack(side="left", anchor="nw")
    right = ttk.Frame(body)
    right.pack(side="left", expand=True, fill="both", padx=8)
    status = tk.StringVar(value="可新录制，或打开本工具保存的电脑录制。")
    ttk.Label(right, textvariable=status, wraplength=450).pack(anchor="w")
    events = tk.Listbox(right, exportselection=False, width=46, height=15)
    events.pack(fill="x")
    fields = {}
    for key, label in (("action", "业务动作／画面标注"), ("expected", "该步预期")):
        ttk.Label(right, text=label).pack(anchor="w")
        fields[key] = ttk.Entry(right)
        fields[key].pack(fill="x")

    def guard(fn):
        def run(*args):
            try:
                return fn(*args)
            except (OSError, RuntimeError, TypeError, ValueError, tk.TclError) as exc:
                messagebox.showerror("电脑录制", str(exc), parent=parent)
        return run

    def current():
        rec = state["recording"]
        if rec is None:
            raise ValueError("请先开始或打开录制")
        return rec

    def display(data):
        image = tk.PhotoImage(master=parent, data=data)
        scale = max(1, math.ceil(image.width() / 550), math.ceil(image.height() / 655))
        state["scale"] = scale
        state["image"] = image.subsample(scale)
        preview.configure(image=state["image"], text="")

    def refresh():
        rec = current()
        if rec.screen is None:
            raise ValueError("录制已停止，可在右侧核对步骤")
        display(rec.screen.capture())

    def active_check():
        rec = state["recording"]
        if rec is not None and rec.screen is not None:
            raise ValueError("请先停止当前录制")

    def start():
        active_check()
        rec = ComputerRecording.start(root)
        state["recording"] = rec
        events.delete(0, "end")
        refresh()
        status.set("正在录制。点按左侧画面，或在聚焦输入框后选择发送文本。")

    def transcribe(annotations=None):
        rec = current()
        result = rec.transcribe(annotations)
        state["candidate_path"] = result["candidate_path"]
        events.delete(0, "end")
        for i, step in enumerate(result["steps"], 1):
            events.insert("end", f"{i}. {step['action']}  {step['gap']}")
        return result

    def stop():
        rec = current()
        rec.stop()
        status.set(f"录制目录 {rec.folder}。选择步骤可查看画面、标注和澄清业务预期。")
        transcribe()

    def reopen():
        active_check()
        folder = filedialog.askdirectory(parent=parent, initialdir=root / "recordings",
                                         title="选择电脑录制目录")
        if folder:
            rec = ComputerRecording.open(folder)
            if rec.folder.parent.resolve() != (root / "recordings").resolve():
                raise ValueError("请选择当前试点 recordings 下的录制目录")
            state["recording"] = rec
            stop()

    def tap(event):
        rec = current()
        if rec.screen is None:
            return
        rec.tap(event.x * state["scale"], event.y * state["scale"])
        refresh()

    def send():
        rec = current()
        value = simpledialog.askstring("发送文本", "当前输入框的文本（可打印 ASCII）", parent=parent)
        if value:
            rec.input_text(value)
            refresh()

    def missing():
        desc = simpledialog.askstring("标记需补录", "缺少哪项业务动作？", parent=parent)
        if desc:
            current().missing(desc)
            status.set("已记录缺口，候选步骤将提示补录。")

    def selected():
        if not events.curselection():
            raise ValueError("请先选择需核对的步骤")
        return events.curselection()[0] + 1

    def show(phase):
        index = selected()
        rec = current()
        step = read(Path(state["candidate_path"]))["steps"][index - 1]
        path = root / step["source"]
        event = read(path) if path.is_file() else {"started": "事件文件缺失"}
        for key, entry in fields.items():
            entry.delete(0, "end")
            entry.insert(0, step[key])
        status.set(f"{step['source']}  {event['started']}  {step['gap']}")
        if event.get(phase) and (rec.folder / event[phase]).is_file():
            display((rec.folder / event[phase]).read_bytes())
        else:
            preview.configure(image="", text="缺少此画面，请补录")

    def save_note():
        index = selected()
        transcribe({index: {key: entry.get() for key, entry in fields.items()}})
        events.selection_set(index - 1)
        show("after")

    preview.bind("<Button-1>", guard(tap))
    events.bind("<<ListboxSelect>>", guard(lambda _: show("after") if events.curselection() else None))
    for host, label, fn in (
        (toolbar, "开始录制", start), (toolbar, "刷新真机画面", refresh),
        (toolbar, "发送文本", send), (toolbar, "标记缺失动作", missing),
        (toolbar, "停止并保存", stop), (toolbar, "重开录制", reopen),
        (right, "查看操作前画面", lambda: show("before")),
        (right, "查看操作后画面", lambda: show("after")),
        (right, "保存本步并更新候选", save_note),
    ):
        ttk.Button(host, text=label, command=guard(fn)).pack(side="left" if host is toolbar else "top")
