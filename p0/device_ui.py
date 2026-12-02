"""Workbench page for preparing a trial. Live operations are explicit buttons."""
import base64
import subprocess
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from . import device


def mount(parent, root: Path):
    panel = ttk.Frame(parent, padding=8)
    panel.pack(fill="both", expand=True)
    panel.columnconfigure(1, weight=1)
    status = tk.StringVar(master=panel, value="选择设备与 APK，打开目标应用，然后观察当前页面。")
    fields = {key: tk.StringVar(master=panel) for key in device.FIELDS}
    fields["mode"].set("read")
    try:
        saved = device.load_pilot(root)
    except FileNotFoundError:
        saved = {}
    except (ValueError, OSError) as error:
        saved = {}
        status.set(f"读取试点失败：{error}")
    for key in fields.keys() & saved.keys():
        fields[key].set(saved[key])

    inputs = {}
    for row, (key, label) in enumerate(device.FIELDS.items()):
        ttk.Label(panel, text=label).grid(row=row, column=0, sticky="w")
        if key in ("serial", "package", "mode"):
            entry = ttk.Combobox(panel, textvariable=fields[key], width=22)
            if key == "mode":
                entry.configure(values=("read", "write"), state="readonly")
        else:
            entry = ttk.Entry(panel, textvariable=fields[key], width=22)
        inputs[key] = entry
        entry.grid(row=row, column=1, sticky="ew")

    screen = ttk.Label(panel, text="当前真机画面")
    screen.grid(row=0, column=3, rowspan=len(fields), padx=8, sticky="n")
    actions = ttk.Frame(panel)
    actions.grid(row=len(fields), column=0, columnspan=4, sticky="w", pady=4)
    ttk.Label(panel, textvariable=status, wraplength=720, justify="left").grid(
        row=len(fields) + 1, column=0, columnspan=4, sticky="w")

    def record():
        return {key: field.get().strip() for key, field in fields.items()}

    def button(holder, title, fn, **grid):
        def click():
            try:
                fn()
            except Exception as error:
                status.set(f"{title}失败：{error}")
        ttk.Button(holder, text=title, command=click).grid(**grid)

    def refresh(key, values):
        inputs[key]["values"] = values
        if len(values) == 1:
            fields[key].set(values[0])
        status.set(f"找到 {len(values)} 项，请在下拉框选择。")

    def choose_apk():
        path = filedialog.askopenfilename(parent=panel, filetypes=[("Android APK", "*.apk")])
        if path:
            fields["apk"].set(path)

    def open_inspector():
        path = filedialog.askopenfilename(parent=panel, title="选择要打开的 Inspector 或 IDE",
                                          filetypes=[("已安装的程序", "*.exe")])
        if path:
            executable = Path(path).resolve(strict=True)
            if executable.suffix.lower() != ".exe" or not executable.is_file():
                raise ValueError("请选择已安装的可执行程序")
            subprocess.Popen([str(executable)])

    def install():
        pilot = record()
        if messagebox.askyesno("安装选定 APK", f"安装到 {pilot['serial']} 并更新已有应用？\n{pilot['apk']}",
                               parent=panel):
            device.install_apk(pilot["serial"], pilot["apk"])
            status.set("已安装，请在手机上打开应用并选择包名。")

    def observe(pilot):
        page = device.observe(pilot)
        image = tk.PhotoImage(master=panel, data=base64.b64encode(page["screenshot"]))
        scale = max(1, (image.width() + 259) // 260, (image.height() + 339) // 340)
        preview = image.subsample(scale)
        screen.configure(image=preview)
        screen.image = preview
        return page

    def inspect():
        page = observe(record())
        status.set(f"当前 {page['serial']} · {page['package']} · {page['activity']}，"
                   f"所选包版本 {page['version'] or '未取得'}。\n可见文字：{'、'.join(page['texts'][:15])}")
        if page["package"] == fields["package"].get():
            for key in ("version", "activity"):
                if not fields[key].get():
                    fields[key].set(page[key])

    def save():
        device.save_pilot(root, record())
        status.set("试点已保存，可以核对起点。")

    def recheck():
        pilot = device.load_pilot(root)
        if any(record()[key] != pilot.get(key, "") for key in fields):
            raise ValueError("请先保存更改，再核对当前试点。")
        if device.apk_digest(pilot["apk"]) != pilot["apk_sha256"]:
            raise ValueError("APK 文件内容已变更，请重新绑定。")
        page = observe(pilot)
        diff = device.check_start(pilot, page)
        if diff:
            status.set("；".join(diff) + f"\n请按约定恢复后重新核对：{pilot['recovery']}")
            return
        confirmed = messagebox.askyesno("核对角色、数据和起点",
            f"请对照真机确认：\n角色：{pilot['role']}\n数据：{pilot['data']}\n"
            f"起点：{pilot['start_state']}\n均相符？", parent=panel)
        status.set("起点核对通过。" if confirmed else f"请恢复并重新核对：{pilot['recovery']}")

    button(panel, "刷新设备", lambda: refresh("serial", device.list_devices()), row=0, column=2)
    button(panel, "浏览 APK", choose_apk, row=1, column=2)
    button(panel, "列出应用", lambda: refresh("package", device.list_packages(fields["serial"].get())),
           row=2, column=2)
    for col, (label, action) in enumerate((("安装所选 APK", install), ("观察页面", inspect),
                                           ("保存试点", save), ("核对 / 恢复起点", recheck),
                                           ("打开 Inspector / IDE", open_inspector))):
        button(actions, label, action, row=0, column=col)
    return panel
