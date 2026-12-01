"""Review physical-phone gestures against that demonstration's own frames."""
import json
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, ttk

from . import finger


def mount(parent, root):
    panel = ttk.Frame(parent)
    panel.pack(fill="both", expand=True, padx=8, pady=8)
    root = Path(root)
    session = None
    path = None
    frames = []
    steps = []
    status = tk.StringVar(value="绑定试点后开始录制，演示者在手机上操作。")
    toolbar = ttk.Frame(panel)
    toolbar.pack(anchor="w")
    ttk.Label(panel, textvariable=status, wraplength=950).pack(anchor="w")
    body = ttk.Frame(panel)
    body.pack(fill="both", expand=True)
    left = ttk.Frame(body)
    left.pack(side="left", fill="y")
    ttk.Label(left, text="本次画面（Ctrl 多选前后画面）").pack()
    scrollbar = ttk.Scrollbar(left)
    scrollbar.pack(side="right", fill="y")
    timeline = tk.Listbox(left, selectmode="extended", exportselection=False, width=23,
                          yscrollcommand=scrollbar.set)
    timeline.pack(fill="y", expand=True)
    scrollbar.configure(command=timeline.yview)
    preview = ttk.Label(body, text="选择时间点核对现场")
    preview.pack(fill="both", expand=True)

    def preview_frame(event=None):
        selection = timeline.curselection()
        if selection:
            image = tk.PhotoImage(master=panel, file=str(path / frames[selection[-1]]["file"]))
            scale = max(1, (image.width() + 659) // 660, (image.height() + 369) // 370)
            preview.image = image.subsample(scale)
            preview.configure(image=preview.image, text="")

    def guarded(fn):
        def run(*args):
            try:
                return fn(*args)
            except (ValueError, OSError, RuntimeError, KeyError, tk.TclError) as exc:
                status.set(str(exc))
        return run

    timeline.bind("<<ListboxSelect>>", guarded(preview_frame))
    table = tk.Listbox(panel, height=4, exportselection=False)
    table.pack(fill="x")
    fields = {}
    for key, caption in (("action", "业务动作 / 控件标注"), ("input", "实际输入"),
                         ("expected", "业务预期（不明留空）")):
        row = ttk.Frame(panel)
        row.pack(fill="x")
        ttk.Label(row, text=caption, width=24).pack(side="left")
        fields[key] = tk.StringVar()
        ttk.Entry(row, textvariable=fields[key]).pack(fill="x")
    gap = tk.BooleanVar()
    ttk.Checkbutton(panel, variable=gap, text="现场无法辨认关键动作，需要补录").pack(anchor="w")

    def render_steps(candidate):
        table.delete(0, "end")
        for n, step in enumerate(candidate.get("steps", []), 1):
            table.insert("end", f"{n}. {step['action']}   {step['input']}   →   "
                         + (step['expected'] or "预期待澄清") + ("   [补录]" if step["gap"] else ""))
        status.set("；".join(candidate.get("questions", [])) or f"已打开 {path.name}")

    def load(directory):
        nonlocal path, frames, steps
        manifest = finger.reopen(directory)
        path = Path(directory)
        frames = manifest["frames"]
        timeline.delete(0, "end")
        preview.configure(image="", text="选择时间点核对现场")
        for n, frame in enumerate(frames, 1):
            timeline.insert("end", f"{n:04d}   {frame['elapsed_ms']} ms")
        candidate_file = path / "candidate.json"
        candidate = json.loads(candidate_file.read_text(encoding="utf-8")) if candidate_file.exists() else {}
        steps = candidate.get("steps", [])
        for value in fields.values():
            value.set("")
        gap.set(False)
        render_steps(candidate)
        if manifest.get("error"):
            status.set("录制中断：" + manifest["error"] + "。请核对已保存的现场并补录缺口。")

    def begin():
        nonlocal session
        if session is not None:
            raise ValueError("录制正在进行")
        session = finger.start(root)
        status.set("正在采集绑定设备画面，请直接在手机上操作，完成后点击结束并保存。")

    def finish():
        nonlocal session
        if session is None:
            raise ValueError("请先开始录制")
        recording = session
        try:
            finger.stop(recording)
        finally:
            session = None
            load(recording.path)

    def choose():
        if session:
            raise ValueError("请先结束当前录制")
        file = filedialog.askopenfilename(parent=panel, initialdir=root / "recordings",
                                          filetypes=[("手指录制清单", "recording.json")])
        if file:
            load(Path(file).parent)

    def change(replace=False):
        nonlocal steps
        if session or path is None:
            raise ValueError("请先结束或打开一次手机手点录制")
        selected = table.curselection()
        item = {key: value.get() for key, value in fields.items()}
        item.update(frames=[frames[i]["file"] for i in timeline.curselection()], gap=gap.get())
        updated = list(steps)
        if replace:
            if not selected:
                raise ValueError("请选择需要修改的步骤")
            updated[selected[0]] = item
        else:
            updated.append(item)
        candidate = finger.annotate(path, updated)
        steps = candidate["steps"]
        render_steps(candidate)
        for value in fields.values():
            value.set("")
        gap.set(False)
        timeline.selection_clear(0, "end")

    def select_step(event):
        selected = table.curselection()
        if selected:
            item = steps[selected[0]]
            for key, value in fields.items():
                value.set(item[key])
            gap.set(item["gap"])
            timeline.selection_clear(0, "end")
            for i, frame in enumerate(frames):
                if frame["file"] in item["frames"]:
                    timeline.selection_set(i)
                    timeline.see(i)
            preview_frame()

    table.bind("<<ListboxSelect>>", guarded(select_step))
    for name, fn in (("开始手机手点录制", begin), ("结束并保存", finish), ("打开手指录制", choose)):
        ttk.Button(toolbar, text=name, command=guarded(fn)).pack(side="left")
    buttons = ttk.Frame(panel)
    buttons.pack(anchor="w")
    for name, fn in (("添加步骤", change), ("保存选中步骤修改", lambda: change(True))):
        ttk.Button(buttons, text=name, command=guarded(fn)).pack(side="left")

    def shutdown(event):
        if event.widget is panel and session:
            session.ending.set()
            session.worker.join()

    panel.bind("<Destroy>", shutdown)
    return panel
