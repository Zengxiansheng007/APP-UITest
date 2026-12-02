"""Review physical-phone gestures against that demonstration's own frames."""
import json
from pathlib import Path
from queue import Empty, Queue
from threading import Thread
import tkinter as tk
from tkinter import filedialog, ttk

from . import finger
from .computer import candidate_file
from .public import invoke
from .review_format import render_review


def show_transcription(panel, result):
    view = tk.Toplevel(panel)
    view.title("手机手录 · 中文候选及来源")
    target = view
    candidates = result.get("candidates", [])
    if any(candidate.get("functional_case") for candidate in candidates):
        tabs = ttk.Notebook(view)
        tabs.pack(fill="both", expand=True)
        summary = tk.Text(tabs, width=95, height=32, wrap="word")
        tabs.add(summary, text="功能用例及待澄清项")
        for candidate in candidates:
            case = candidate.get("functional_case") or candidate["case"]
            summary.insert("end", render_review(case, full=True) + "\n")
            for question in candidate.get("functional_questions", candidate["questions"]):
                summary.insert("end", f"待澄清：{question}\n")
        summary.configure(state="disabled")
        target = ttk.Frame(tabs)
        tabs.add(target, text="原始触点步骤与完整记录")
    text = tk.Text(target, width=95, height=32, wrap="word")
    text.pack(fill="both", expand=True)
    text.insert("1.0", json.dumps(result, ensure_ascii=False, indent=2))
    text.configure(state="disabled")
    return view


def mount(parent, root):
    panel = ttk.Frame(parent)
    panel.pack(fill="both", expand=True, padx=8, pady=8)
    root = Path(root)
    current_result = None
    path = None
    frames = []
    steps = []
    status = tk.StringVar(value="指定已核对的触屏设备。可见终端提示两路就绪后，在手机上操作；回到该终端按 Ctrl+C 收件。")
    toolbar = ttk.Frame(panel)
    toolbar.pack(anchor="w")
    ttk.Label(toolbar, text="触屏节点").pack(side="left")
    touch_device = tk.StringVar()
    ttk.Entry(toolbar, textvariable=touch_device, width=22).pack(side="left")
    enable_touches = tk.BooleanVar(value=False)
    ttk.Checkbutton(panel, variable=enable_touches,
                    text="允许本段临时开启手机「显示点按操作」，结束后恢复原值").pack(anchor="w")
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
        current = candidate_file(path)
        candidate = json.loads(current.read_text(encoding="utf-8")) if current.exists() else {}
        steps = candidate.get("steps", [])
        for value in fields.values():
            value.set("")
        gap.set(False)
        render_steps(candidate)
        if manifest.get("error"):
            status.set("录制中断：" + manifest["error"] + "。请核对已保存的现场并补录缺口。")

    def begin():
        nonlocal current_result
        if current_result and not current_result.exists():
            raise ValueError("当前终端仍在采集或收尾，请查看该终端")
        response = invoke("app-record", dict(root=str(root), mode="finger", evidence_kind="live",
                          manual_requested=True, device_path=touch_device.get().strip(),
                          allow_temporary_show_touches=enable_touches.get()))
        if response["status"] != "returned":
            raise ValueError(response["reason"])
        result = response["result"]
        if result.get("state") != "starting":
            raise ValueError(str(result.get("reason", result)))
        current_result = Path(result["result"])
        status.set(f"请查看「Android P0 手录 {result['recording_id'][:8]}」终端。收尾结果将保存于 {current_result}")

    def show_receipt():
        if current_result is None or not current_result.is_file():
            raise ValueError("尚未收到收尾结果，请查看录制终端")
        status.set(current_result.read_text(encoding="utf-8"))

    def open_pair():
        video = filedialog.askopenfilename(parent=panel, initialdir=root / "recordings",
                                            filetypes=[("原生录屏", "*.mp4")])
        if not video:
            return
        touch = Path(video).with_suffix(".touch.json")
        if not touch.is_file():
            selected = filedialog.askopenfilename(parent=panel, initialdir=Path(video).parent,
                                                  filetypes=[("同次被动触点", "*.touch.json")])
            if not selected:
                return
            touch = Path(selected)
        request = dict(root=str(root), action="transcribe", branch="android-appium", mode="finger",
                       video=video, touch=str(touch))
        mailbox = Queue()
        button.configure(state="disabled")
        status.set("正在核对同次原件并转写中文候选")

        def transcribe():
            try:
                mailbox.put(invoke("test-case-authoring", request))
            except Exception as exc:
                mailbox.put(dict(status="invalid", reason=str(exc)))

        def receive():
            try:
                response = mailbox.get_nowait()
            except Empty:
                panel.after(150, receive)
                return
            button.configure(state="normal")
            if response["status"] != "returned":
                status.set(response["reason"])
                return
            result = response["result"]
            show_transcription(panel, result)
            status.set("已打开本次转写结果，可核对触点编号、视频时段及待澄清项。")

        Thread(target=transcribe, daemon=True).start()
        panel.after(150, receive)

    def choose():
        file = filedialog.askopenfilename(parent=panel, initialdir=root / "recordings",
                                          filetypes=[("手指录制清单", "recording.json")])
        if file:
            load(Path(file).parent)

    def change(replace=False):
        nonlocal steps
        if path is None:
            raise ValueError("请先打开历史画面录制")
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
    for name, fn in (("在可见终端开始手录", begin), ("查看收尾结果", show_receipt), ("打开历史画面录制", choose)):
        ttk.Button(toolbar, text=name, command=guarded(fn)).pack(side="left")
    button = ttk.Button(toolbar, text="打开双原件并转写", command=guarded(open_pair))
    button.pack(side="left")
    buttons = ttk.Frame(panel)
    buttons.pack(anchor="w")
    for name, fn in (("添加步骤", change), ("保存选中步骤修改", lambda: change(True))):
        ttk.Button(buttons, text=name, command=guarded(fn)).pack(side="left")

    return panel
