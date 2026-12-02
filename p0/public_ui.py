"""Invoke individual installed capabilities against the current workbench pilot."""
import json
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, ttk
from .public import catalog, invoke


def mount(parent, root, choices=None):
    form = ttk.Frame(parent, padding=10)
    form.pack(fill="both", expand=True)
    ttk.Label(form, text="选择入口并打开请求文件，可在运行前核对试点目录和参数。").pack(anchor="w")
    available = choices or list(catalog()["entries"])
    name = tk.StringVar(value=available[0])
    ttk.Combobox(form, state="readonly", textvariable=name, values=available).pack(anchor="w")
    editor = tk.Text(form, height=10)
    editor.pack(fill="x")
    editor.insert("1.0", json.dumps({"root": str(root)}, ensure_ascii=False, indent=2))
    result = tk.Text(form, wrap="word")
    def show(value):
        result.delete("1.0", "end")
        result.insert("1.0", value)
    def open_request():
        file = filedialog.askopenfilename(filetypes=[("JSON", "*.json")])
        if file:
            try:
                body = Path(file).read_text(encoding="utf-8-sig")
            except OSError as exc:
                show(str(exc))
                return
            editor.delete("1.0", "end")
            editor.insert("1.0", body)
    def submit():
        try:
            request = json.loads(editor.get("1.0", "end"))
            show(json.dumps(invoke(name.get(), request), ensure_ascii=False, indent=2, default=str))
        except ValueError as exc:
            show(str(exc))
    buttons = ttk.Frame(form)
    buttons.pack(anchor="w")
    ttk.Button(buttons, text="打开请求文件", command=open_request).pack(side="left")
    ttk.Button(buttons, text="执行所选入口", command=submit).pack(side="left")
    result.pack(fill="both", expand=True)
    return form
