"""Android trial binding and live, serial-scoped ADB observations."""
from pathlib import Path
import hashlib
import json
import os
import re
import shlex
import subprocess
import tempfile
import uuid
import xml.etree.ElementTree as ET


FIELDS = {
    "serial": "设备序列号", "apk": "APK 文件", "package": "应用包名",
    "version": "包版本 versionName", "activity": "起始 Activity（完整类名）",
    "start_text": "起点可见文字（完全匹配）", "goal": "核心业务目标",
    "role": "测试角色", "data": "关键数据", "start_state": "起始状态",
    "success": "成功条件", "recovery": "页面及数据恢复办法", "mode": "路径类型",
    "lookup": "写入后查回本次记录的方法",
}


def encode_input_text(text):
    if not isinstance(text, str) or not text or not text.isascii() or not text.isprintable() or "%s" in text:
        raise ValueError("ADB 文本输入仅支持可打印 ASCII，原文中不能含 %s")
    return shlex.quote(text.replace(" ", "%s"))


def apk_digest(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def pilot_record(pilot, evidence_kind):
    record = {}
    for key in FIELDS:
        value = pilot.get(key, "")
        if not isinstance(value, str):
            raise ValueError(f"请用文字填写{FIELDS[key]}")
        record[key] = value.strip()
    for key, value in record.items():
        if not value and (key != "lookup" or record["mode"] == "write"):
            raise ValueError(f"请填写{FIELDS[key]}")
    if record["mode"] not in ("read", "write"):
        raise ValueError("请选择 read 或 write")
    validate_package(record["package"])
    path = Path(record["apk"]).resolve(strict=True)
    if path.suffix.lower() != ".apk" or not path.is_file():
        raise ValueError("请选择 APK 安装文件")
    record.update(apk=str(path), apk_sha256=apk_digest(path), evidence_kind=evidence_kind)
    if "goals" in pilot:
        goals = pilot["goals"]
        if not isinstance(goals, list) or not goals:
            raise ValueError("请按演示顺序提供业务目标、终点控件和成功条件")
        for goal in goals:
            if (not isinstance(goal, dict) or goal.keys() - {"goal", "through_control", "success", "output", "previous_output"}
                    or any(not isinstance(goal.get(k), str) or not goal[k].strip() for k in ("goal", "through_control"))
                    or any(not isinstance(v, str) for v in goal.values())):
                raise ValueError("目标需给出名称和终点控件，预期或前置产出可留待澄清")
        record["goals"] = goals
    return record


def save_pilot(root, pilot, *, evidence_kind="live"):
    record = pilot_record(pilot, evidence_kind)
    persist_binding(Path(root), record)
    return record


def persist_binding(root, record):
    root.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=root, delete=False, mode="w", encoding="utf-8") as file:
        name = file.name
        try:
            json.dump(record, file, ensure_ascii=False, indent=2)
        except BaseException:
            file.close()
            Path(name).unlink(missing_ok=True)
            raise
    try:
        try:
            if os.name == "nt":
                os.rename(name, root / "pilot.json")  # Windows rename refuses an existing destination.
            else:
                os.link(name, root / "pilot.json")
        except FileExistsError:
            if load_pilot(root) != record:
                raise ValueError("该目录已绑定另一试点，请为不同绑定使用新目录")
    finally:
        Path(name).unlink(missing_ok=True)


def load_pilot(root):
    return json.loads((Path(root) / "pilot.json").read_text(encoding="utf-8"))


def validate_package(package):
    if not re.fullmatch(r"[A-Za-z]\w*(?:\.[A-Za-z]\w*)*", package, re.ASCII):
        raise ValueError("应用包名格式无效")


def adb(*args, timeout=30, isolate_console=False):
    try:
        flags = subprocess.CREATE_NEW_PROCESS_GROUP if isolate_console and os.name == "nt" else 0
        result = subprocess.run(["adb", *args], capture_output=True, timeout=timeout, creationflags=flags)
    except FileNotFoundError as exc:
        raise RuntimeError("请将 Android SDK platform-tools 中的 adb 加入 PATH") from exc
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("ADB 操作超时，请检查设备连接") from exc
    if result.returncode:
        raise RuntimeError((result.stderr or result.stdout).decode("utf-8", "replace").strip())
    return result.stdout


def list_devices(transport=None):
    lines = (transport or adb)("devices").decode().splitlines()
    return [parts[0] for line in lines if len(parts := line.split()) == 2 and parts[1] == "device"]


def install_apk(serial, path):
    path = Path(path)
    if not path.is_file() or path.suffix.lower() != ".apk":
        raise ValueError("请选择 APK 安装文件")
    if serial not in list_devices():
        raise ValueError("请选择已在线并授权的真机")
    output = adb("-s", serial, "install", "-r", str(path.resolve()), timeout=180)
    if b"Success" not in output:
        raise RuntimeError(output.decode("utf-8", "replace"))


def list_packages(serial):
    if serial not in list_devices():
        raise ValueError("请选择已在线并授权的真机")
    result = adb("-s", serial, "shell", "pm", "list", "packages", "-3")
    return sorted(line[8:] for line in result.decode().splitlines() if line.startswith("package:"))


def check_start(pilot, observation):
    differences = []
    for key in ("serial", "package", "version", "activity"):
        actual = observation.get(key)
        if not actual or actual != pilot[key]:
            differences.append(f"{FIELDS[key]}：预期 {pilot[key]}，实际 {actual or '未读到'}")
    if pilot["start_text"] not in observation.get("texts", []):
        differences.append(f"未找到起点文字「{pilot['start_text']}」")
    if pilot.get("apk_sha256") and pilot["apk_sha256"] != observation.get("apk_sha256"):
        differences.append(f"已安装 APK 摘要不符：预期 {pilot['apk_sha256']}，"
                           f"实际 {observation.get('apk_sha256') or '未读到'}")
    return differences


def visible_texts(source, package):
    return [value for node in ET.fromstring(source).iter()
            if node.get("package") == package and node.get("visible-to-user") != "false"
            and node.get("displayed") != "false"
            for key in ("text", "content-desc") if (value := node.get(key))]


def observe(pilot, *, transport=None, page_source=None):
    serial = pilot["serial"]
    package = pilot["package"]
    validate_package(package)
    if serial not in list_devices(transport):
        raise RuntimeError(f"目标设备未在线或未授权：{serial}")

    def run(*args):
        return (transport or adb)("-s", serial, *args)

    def shell(*args):
        return run("shell", *args).decode("utf-8", "replace")

    windows = shell("dumpsys", "window", "windows")
    focus_pattern = r"mCurrentFocus=.*?\s([\w.]+)/([\w.$]+)"
    match = re.search(focus_pattern, windows)
    if match is None:
        match = re.search(focus_pattern, shell("dumpsys", "window"))
    actual_package, activity = match.groups() if match else ("", "")
    if activity.startswith("."):
        activity = actual_package + activity
    version = re.search(r"^\s*versionName=(.+)$", shell("dumpsys", "package", package), re.M)
    installed_digest = ""
    if pilot.get("apk_sha256"):
        paths = [line[8:] for line in shell("pm", "path", package).splitlines()
                 if line.startswith("package:")]
        base = next((path for path in paths if path.endswith("/base.apk")), None)
        if not base and len(paths) == 1:
            base = paths[0]
        if base:
            checksums = shell("sha256sum", shlex.quote(base)).split()
            installed_digest = checksums[0] if checksums else ""
    screenshot = run("exec-out", "screencap", "-p")
    if not screenshot.startswith(b"\x89PNG\r\n\x1a\n"):
        raise RuntimeError("未能读取设备 PNG 画面")
    if page_source is None:
        remote = f"/data/local/tmp/p0-{uuid.uuid4().hex}.xml"
        try:
            shell("uiautomator", "dump", remote)
            page_source = run("exec-out", "cat", remote)
        finally:
            shell("rm", "-f", remote)
    texts = visible_texts(page_source, package)
    return dict(serial=serial, package=actual_package, version=version[1].strip() if version else "",
                activity=activity, texts=texts, screenshot=screenshot, apk_sha256=installed_digest)
