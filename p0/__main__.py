"""Launch the local P0 workbench with python -m p0 [--root DIR]."""
import argparse
import json
import sys
from importlib import import_module
from pathlib import Path
import tkinter as tk
from tkinter import ttk

TABS = [
    ("项目 Skill", "public_ui"),
    ("试点与起点", "device_ui"),
    ("电脑操控", "computer_ui"),
    ("手机手点", "finger_ui"),
    ("规则与全文评审", "review_ui"),
    ("候选对照与交接", "handoff_ui"),
    ("Appium 探索", "app-explore"),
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
        if module == "app-explore":
            from .public_ui import mount
            mount(panel, root, ["app-explore", "app-evidence", "app-verify", "app-report"])
        else:
            import_module(f"p0.{module}").mount(panel, root)
    return notebook


def main():
    parser = argparse.ArgumentParser(description="Android P0 本地测试工作台")
    parser.add_argument("--root", type=Path, default=Path("runs") / "pilot")
    commands = parser.add_subparsers(dest="command")
    commands.add_parser("list", help="列出本端发布的入口及版本")
    call = commands.add_parser("invoke", help="按完整名称调用单项入口")
    call.add_argument("entry")
    call.add_argument("--request", type=Path, help="UTF-8 JSON 请求")
    args = parser.parse_args()
    if args.command:
        from .public import catalog, invoke
        if args.command == "list":
            result = catalog()
        else:
            try:
                body = json.loads(args.request.read_text(encoding="utf-8-sig")) if args.request else {}
                result = invoke(args.entry, body)
            except (OSError, ValueError) as exc:
                result = dict(status="invalid", reason=str(exc))
        sys.stdout.buffer.write(json.dumps(result, ensure_ascii=False, default=str).encode("utf-8") + b"\n")
        return int(result.get("status") in ("missing", "invalid"))
    root = args.root.resolve()
    root.mkdir(exist_ok=True, parents=True)
    window = tk.Tk()
    build(window, root)
    window.mainloop()


if __name__ == "__main__":
    raise SystemExit(main())
