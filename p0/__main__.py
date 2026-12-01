"""Launch the local P0 workbench with python -m p0 [--root DIR]."""
import argparse
from importlib import import_module
from pathlib import Path
import tkinter as tk
from tkinter import ttk

TABS = [
    ("试点与起点", "device_ui"),
    ("电脑操控", "computer_ui"),
    ("手机手点", "finger_ui"),
    ("规则与全文评审", "review_ui"),
    ("候选对照与交接", "handoff_ui"),
    ("真机探索", "explore_ui"),
    ("脚本与回放", "replay_ui"),
]


def build(window, root):
    window.title("Android P0 测试工作台")
    window.geometry("1150x820")
    notebook = ttk.Notebook(window)
    notebook.pack(fill="both", expand=True)
    for label, module in TABS:
        panel = ttk.Frame(notebook)
        notebook.add(panel, text=label)
        import_module(f"p0.{module}").mount(panel, root)
    return notebook


def main():
    parser = argparse.ArgumentParser(description="Android P0 本地测试工作台")
    parser.add_argument("--root", type=Path, default=Path("runs") / "pilot")
    root = parser.parse_args().root.resolve()
    root.mkdir(exist_ok=True, parents=True)
    window = tk.Tk()
    build(window, root)
    window.mainloop()


if __name__ == "__main__":
    main()
