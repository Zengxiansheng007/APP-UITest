"""Windows visible-console worker for a passive Android capture."""
import json
from pathlib import Path
import re
import signal
import subprocess
import sys
import threading
import time

from .device import adb
from .record_entry import collect, write_json


class AndroidCapture:
    def __init__(self, request, video, serial):
        self.serial = serial
        self.node = request["device_path"]
        self.video = video
        self.remote = "/data/local/tmp/p0-" + video.stem
        self.limit = request.get("time_limit_s", 180)
        self.processes = {}
        self.stop = threading.Event()
        self.streams = []
        self.previous = None
        self.allow_touch_change = request.get("allow_temporary_show_touches") is True
        self.settings_user = None
        self.restore_touch_args = None

    def shell(self, *args):
        return adb("-s", self.serial, "shell", *args, timeout=6).decode("utf-8", "replace").strip()

    def read_touch_setting(self):
        try:
            value = self.shell("settings", "--user", self.settings_user, "get", "system", "show_touches")
        except (OSError, RuntimeError) as exc:
            raise ValueError(f"无法读取目标用户的显示点按操作设置：{exc}") from exc
        if value not in ("0", "1", "null"):
            raise ValueError("无法识别目标用户的 show_touches 原值")
        return value

    def prepare_visible_touches(self, pair):
        try:
            user = self.shell("am", "get-current-user")
        except (OSError, RuntimeError) as exc:
            raise ValueError(f"无法读取 Android 当前用户以核验显示点按操作：{exc}") from exc
        if not re.fullmatch(r"[0-9]+", user):
            raise ValueError("无法识别 Android 当前用户，不能核验显示点按操作")
        self.settings_user = user
        old = self.read_touch_setting()
        state = pair["show_touches"] = dict(android_user=user, original=old, temporary=False)
        if old == "1":
            return
        if not self.allow_touch_change:
            raise ValueError("设备未开启显示点按操作。请在设备上开启，或在录制请求中授权临时开启并恢复")
        prefix = ("settings", "--user", user)
        restore = (*prefix, "delete", "system", "show_touches") if old == "null" else (
            *prefix, "put", "system", "show_touches", old)
        state.update(temporary=True, restored=False, recovery_argv=["adb", "-s", self.serial, "shell", *restore])
        # Write recovery information before changing the setting, including if the terminal loses power.
        write_json(self.video.with_suffix(".touch.json"), pair)
        self.restore_touch_args = restore
        try:
            self.shell(*prefix, "put", "system", "show_touches", "1")
            if self.read_touch_setting() != "1":
                raise ValueError("设备未接受显示点按操作设置")
        except (OSError, RuntimeError) as exc:
            raise ValueError(f"设备拒绝临时开启显示点按操作：{exc}") from exc

    def restore_visible_touches(self, pair):
        if self.restore_touch_args is None:
            return
        state = pair["show_touches"]
        try:
            if self.read_touch_setting() != state["original"]:
                self.shell(*self.restore_touch_args)
            if self.read_touch_setting() != state["original"]:
                raise ValueError("读回值与原值不同")
        except (OSError, RuntimeError, ValueError) as exc:
            command = subprocess.list2cmdline(state["recovery_argv"])
            raise ValueError(f"显示点按操作原值未确认恢复。重连原设备后执行 {command} 并读回核验：{exc}") from exc
        state["restored"] = True

    def clock(self):
        # PowerManager formats this field against SystemClock.uptimeMillis(), the getevent clock domain.
        sample = self.shell("dumpsys", "power")
        match = re.search(r"\bmLastWakeTime=(\d+) \((?:(\d+) ms ago|now)\)", sample)
        if not match:
            raise ValueError("无法核实与触点同域的设备单调时钟")
        return int(match[1]) + int(match[2] or 0)

    def geometry(self):
        viewports = [line for line in self.shell("dumpsys", "input").splitlines()
                     if ("INTERNAL" in line or "displayId=0," in line) and "orientation=" in line
                     and "logicalFrame=" in line]
        for line in viewports:
            orientation = re.search(r"orientation=(\d+)", line)
            frame = re.search(r"logicalFrame=\[\s*0,\s*0,\s*(\d+),\s*(\d+)\]", line)
            if not frame:
                frame = re.search(r"logicalFrame=Rect\(0,\s*0\s*-\s*(\d+),\s*(\d+)\)", line)
            if (orientation and int(orientation[1]) in range(4) and frame and min(map(int, frame.groups())) > 0
                    and re.search(r"\bdisplayId=0\b", line)):
                return int(orientation[1]), list(map(int, frame.groups()))
        raise ValueError("无法核实设备默认显示方向及有效画面")

    def spawn(self, name, command, output):
        pidfile = self.remote + "." + name + ".pid"
        script = f"export P0_CAPTURE_ID={self.video.stem}; echo $$ > {pidfile} && exec {command}"
        stream = output.open("wb")
        self.streams.append(stream)
        error = (output.parent / (name + ".stderr")).open("wb")
        self.streams.append(error)
        self.processes[name] = subprocess.Popen(["adb", "-s", self.serial, "exec-out", script],
                                                stdout=stream, stderr=error,
                                                creationflags=subprocess.CREATE_NEW_PROCESS_GROUP)

    def command_pid(self, name):
        # Recheck command identity before using a remote PID after disconnect/reconnect.
        value = self.shell("cat " + self.remote + "." + name + ".pid 2>/dev/null || true")
        if not value.isdecimal():
            return None
        command = self.shell(f"cat /proc/{value}/cmdline 2>/dev/null || true").replace("\x00", " ")
        signature = self.node if name == "getevent" else self.remote + ".mp4"
        if not command.startswith(name + " ") or signature not in command.split():
            return None
        # A reused PID can belong to another recording of the same input device.
        owner = self.shell(f"tr '\\000' '\\n' < /proc/{value}/environ 2>/dev/null | "
                           f"grep -Fx P0_CAPTURE_ID={self.video.stem} || true")
        return value if owner == "P0_CAPTURE_ID=" + self.video.stem else None

    def start(self, pair):
        if type(self.limit) is not int or not 10 <= self.limit <= 180:
            raise ValueError("单段时限须为 10 到 180 秒")
        orientation, size = self.geometry()
        caps = self.shell("getevent", "-lp", self.node)
        if "monotonic clock" in caps.lower():
            raise ValueError("触屏未能启用设备单调时钟")
        axes = []
        for axis in ("X", "Y"):
            match = re.search(r"ABS_MT_POSITION_" + axis + r".*?\bmin\s+(-?\d+),\s*max\s+(-?\d+)", caps)
            if not match or int(match[1]) >= int(match[2]) or "INPUT_PROP_DIRECT" not in caps:
                raise ValueError("目标触屏权限不足或无法确认直接触屏坐标范围")
            axes.append(list(map(int, match.groups())))
        pair.update(device_path=self.node, orientation=orientation, display_size=size, active_rect=[0, 0, *size],
                    x_range=axes[0], y_range=axes[1])
        self.previous = signal.signal(signal.SIGINT, lambda *_: self.stop.set())
        self.prepare_visible_touches(pair)
        self.spawn("getevent", "getevent -lt " + self.node, self.video.parent / "getevent.raw")
        pair["video_origin_device_ms"] = self.clock()  # Earliest possible first frame, conservative for end coverage.
        self.spawn("screenrecord", f"screenrecord --time-limit {self.limit} {self.remote}.mp4",
                   self.video.parent / "screenrecord.log")
        deadline = time.monotonic() + 12
        while time.monotonic() < deadline and not self.stop.is_set():
            if any(p.poll() is not None for p in self.processes.values()):
                raise ValueError("录屏或目标触屏进程提前退出，请核对权限和设备连接")
            reader = self.command_pid("getevent")
            if reader and self.command_pid("screenrecord"):
                # FD proof uses the actual long-lived reader, not access(2) or a short-lived permission probe.
                files = self.shell("ls", "-l", f"/proc/{reader}/fd")
                if self.node in (line.rsplit(" -> ", 1)[-1] for line in files.splitlines()):
                    raw = self.video.parent / "getevent.raw"
                    if b"monotonic clock" in raw.read_bytes().lower():
                        raise ValueError("触屏未能启用设备单调时钟")
                    if self.shell("test -s " + self.remote + ".mp4 && echo ready || echo pending") == "ready":
                        start = self.clock()
                        if self.stop.is_set():
                            break
                        if all(p.poll() is None for p in self.processes.values()):
                            return start
            time.sleep(.2)
        if self.stop.is_set():
            raise ValueError("两路就绪前已收到停止请求")
        raise ValueError("未能核实录屏写入与目标触屏打开状态")

    def monitor(self, pair, announce):
        warned = False
        while True:
            interrupted = self.stop.wait(.35)
            current = self.clock()
            elapsed = current - pair["video_origin_device_ms"]
            if self.geometry() != (pair["orientation"], pair["display_size"]):
                return "显示方向或有效画面变化，请另开一段"
            if self.read_touch_setting() != "1" or self.shell("am", "get-current-user") != self.settings_user:
                return "显示点按操作已关闭或设备用户已切换，请另开一段"
            if not warned and elapsed >= max(0, self.limit - 10)*1000:
                announce("接近单段上限，请准备结束")
                warned = True
            if elapsed >= self.limit*1000:
                return "达到单段上限，请另开一段"
            if any(p.poll() is not None for p in self.processes.values()):
                return "录屏或触屏采集意外中断"
            pair["valid_device_ms"][1] = current
            if interrupted:
                return ""

    def finish(self, pair):
        failures = []
        try:
            self.finish_processes(pair)
        except (RuntimeError, ValueError, OSError, subprocess.SubprocessError) as exc:
            failures.append(str(exc))
        finally:
            try:
                self.restore_visible_touches(pair)
            except (RuntimeError, ValueError, OSError, subprocess.SubprocessError) as exc:
                failures.append(str(exc))
            finally:
                if self.previous is not None:
                    signal.signal(signal.SIGINT, self.previous)
        if failures:
            raise RuntimeError("；".join(failures))

    def finish_processes(self, pair):
        failures = []
        for name, process in reversed(list(self.processes.items())):
            try:
                if process.poll() is None:
                    pid = self.command_pid(name)
                    if not pid:
                        raise ValueError("无法确认设备采集进程归属")
                    self.shell("kill", "-2" if name == "screenrecord" else "-15", pid)
                process.wait(timeout=12)
            except (RuntimeError, ValueError, OSError, subprocess.SubprocessError) as exc:
                failures.append(f"{name} 收尾失败 {exc}")
                if process.poll() is None:
                    try:
                        process.kill()
                        process.wait(timeout=4)
                    except (OSError, subprocess.SubprocessError) as stop_error:
                        failures.append(f"{name} 本地采集进程未确认结束 {stop_error}")
        for stream in self.streams:
            stream.close()
        raw = self.video.parent / "getevent.raw"
        if raw.is_file():
            pair["raw_getevent"] = raw.read_text("utf-8", errors="replace")
        if "screenrecord" in self.processes:
            try:
                adb("-s", self.serial, "pull", self.remote + ".mp4", str(self.video))
                # Only reclaim the files belonging to this randomly named, collected segment.
                if not failures:
                    self.shell("rm", "-f", *(self.remote + suffix for suffix in (".mp4",".getevent.pid",".screenrecord.pid")))
            except (OSError, RuntimeError) as exc:
                failures.append("保留设备材料 " + self.remote + "：" + str(exc))
        if failures:
            raise RuntimeError("；".join(failures))


def main():
    envelope = Path(sys.argv[1])
    options = json.loads(envelope.read_text("utf-8"))
    try:
        result = collect(options["request"], options["pilot"], envelope.parent, options["recording_id"])
    except Exception as exc:
        result = dict(recording_id=options["recording_id"], state="partial", reason=str(exc))
    write_json(envelope.parent / "result.json", result)
    print(json.dumps(result, ensure_ascii=False, indent=2), flush=True)
    # Keep locations readable before Windows disposes of the dedicated console.
    if sys.stdin.isatty():
        try:
            input("收件结果已保存，按 Enter 关闭窗口。")
        except (KeyboardInterrupt, EOFError):
            pass


if __name__ == "__main__":
    main()
