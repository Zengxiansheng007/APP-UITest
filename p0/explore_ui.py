"""Workbench entry for selecting the Agent's final version and inspecting its evidence."""
import json
import os
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from tkinter.scrolledtext import ScrolledText

from .exploration import Exploration, save_json
from .explore_model import ask_provider
from .review import ReviewStore


def mount(parent, root):
    root = Path(root)
    session = Exploration(root)
    top = ttk.Frame(parent, padding=6)
    top.pack(fill="x")
    choice = ttk.Combobox(top, width=45, state="readonly")
    choice.pack(side="left")
    development = tk.BooleanVar(master=parent)
    ttk.Checkbutton(top, variable=development, text="已评审单步开发试验").pack(side="left")
    toolbar = ttk.Frame(parent)
    toolbar.pack(fill="x")
    status = tk.StringVar(master=parent, value="先选择定稿并交给 Agent，或在这里逐步操作。")
    ttk.Label(parent, textvariable=status, wraplength=840).pack(fill="x")
    pages = ttk.Notebook(parent)
    pages.pack(fill="both", expand=True)
    steps = ttk.Frame(pages)
    provider = ttk.Frame(pages)
    pages.add(steps, text="定稿、控件与证据")
    pages.add(provider, text="可选厂商原文探索")
    ttk.Label(steps, text="根据当步业务操作和现场控件树编辑单步 JSON，核对确定性读值与超时规则。").pack(anchor="w")
    plan = ScrolledText(steps, height=6, wrap="word")
    plan.pack(fill="x")
    sample = dict(action="tap", target={"resource-id":"从当前控件树填写"},
                  read={"class":"android.widget.EditText"}, attribute="focused",
                  expected="true", timeout_s=3, on_timeout="failed")
    plan.insert("1.0", json.dumps(sample, ensure_ascii=False, indent=2))
    output = ScrolledText(steps, wrap="word", height=15)
    output.pack(fill="both", expand=True)

    def display(data):
        output.delete("1.0", "end")
        output.insert("1.0", data if isinstance(data, str) else json.dumps(data, ensure_ascii=False, indent=2))
        pages.select(steps)

    def button(box, title, fn, side="left"):
        def invoke():
            try:
                fn()
            except Exception as exc:
                status.set(f"{title}遇阻：{exc}")
        ttk.Button(box, text=title, command=invoke).pack(side=side)

    options = {}

    def refresh():
        options.clear()
        for row in ReviewStore(root).versions():
            if row["state"] == "final":
                label = f"{row['title']} · v{row['version']} · {row['id']}"
                options[label] = row
        choice.configure(values=list(options))
        if options:
            choice.current(0)

    def select():
        if choice.get() not in options:
            raise ValueError("请先刷新并选择已定稿版本")
        row = options[choice.get()]
        session.select(row["id"], row["version"], formal=not development.get())
        display(session.context())
        status.set(f'已选定版本。在项目目录启动 MCP：python -m p0.explore_mcp --root "{root.resolve()}"')

    def prepare():
        context = session.context()
        pilot = context["pilot"]
        case = context["review"]["case"]
        confirmed = messagebox.askyesno("复核定稿与起点",
            f"定稿 v{context['review']['version']} · {case['title']}\n"
            f"用例：{case['role']} / {case['data']} / {case['preconditions']}\n"
            f"试点：{pilot['role']} / {pilot['data']} / {pilot['start_state']}\n"
            "已核对现场、测试数据及角色？", parent=parent)
        if confirmed:
            display(session.prepare(True))
            status.set("起点通过，可以观察控件并执行第一步。")

    def execute():
        action = json.loads(plan.get("1.0", "end-1c"))
        session.step(action)
        display(session.report)
        status.set(f"现场报告：{session.report_path}")

    def report():
        path = filedialog.askopenfilename(parent=parent, initialdir=root/"explorations",
            filetypes=[("探索报告和控件树", "*.json *.xml")])
        if path:
            display(Path(path).read_text(encoding="utf-8"))

    for box, title, fn in [(top,"刷新", refresh), (top,"选定并交接", select),
                           (toolbar,"核对并开始", prepare), (toolbar,"观察控件", lambda: display(session.page())),
                           (toolbar,"执行当前步骤", execute), (toolbar,"仅复查当步断言", lambda: display(session.resume())), (toolbar,"打开报告或现场", report)]:
        button(box, title, fn)
    refresh()
    endpoint = tk.StringVar(master=parent, value=os.getenv("P0_MODEL_ENDPOINT", ""))
    model = tk.StringVar(master=parent, value=os.getenv("P0_MODEL_NAME", ""))
    for title, var in [("厂商完整 Chat Completions HTTPS 地址", endpoint), ("模型名", model)]:
        ttk.Label(provider, text=title).pack(anchor="w")
        ttk.Entry(provider, textvariable=var).pack(fill="x")
    ttk.Label(provider, text="贴入本步准备发送的原始界面文字（可包含样例编号）；下方按钮会将全文发送给所选厂商。").pack(anchor="w")
    raw = ScrolledText(provider, height=8)
    raw.pack(fill="x")
    answer = ScrolledText(provider, height=8)
    answer.pack(fill="both", expand=True)

    def propose():
        context = session.context()
        original = raw.get("1.0","end-1c")
        if not messagebox.askyesno("确认本次模型请求",
            f"{endpoint.get()}\n模型 {model.get()}\n发送编辑框中的完整原文？", parent=parent):
            return
        suggestion = ask_provider(endpoint.get(), model.get(), original)
        entry = dict(context=context, endpoint=endpoint.get(), model=model.get(),
                     original=original, proposal=suggestion)
        save_json(root / "exploration-proposal.json", entry)
        answer.delete("1.0", "end")
        answer.insert("1.0", suggestion)
        status.set("建议已保存，Agent 可调用 proposal 查阅，再独立观察真机。")

    button(provider, "发送本步原文并查看建议", propose, side="bottom")
    return top
