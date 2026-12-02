"""Windows visible-console worker for a passive Android capture."""
import json
from datetime import datetime, timezone
from functools import partial
from queue import SimpleQueue
from threading import Thread
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import time

from .device import adb as device_adb
from .frame_clock import sample_bridge
from .record_entry import collect, decoder, video_info, write_json


NATIVE_LIMIT = 180
SESSION_LIMIT = 600
adb = partial(device_adb, isolate_console=True)  # The recorder, not a transient ADB query, handles Ctrl+C.


class AndroidCapture:
    def __init__(self, request, video, serial, stop_requested=lambda: False):
        self.serial = serial
        self.node = request["device_path"]
        self.video = video
        self.remote = "/data/local/tmp/p0-" + video.stem
        self.request = request
        self.limit = request.get("time_limit_s", SESSION_LIMIT)
        self.parts = []
        self.processes = {}
        self.stop_requested = stop_requested
        self.streams = []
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
        signature = self.node if name == "getevent" else self.parts[-1]["remote"]
        if not command.startswith(name + " ") or signature not in command.split():
            return None
        # A reused PID can belong to another recording of the same input device.
        owner = self.shell(f"tr '\\000' '\\n' < /proc/{value}/environ 2>/dev/null | "
                           f"grep -Fx P0_CAPTURE_ID={self.video.stem} || true")
        return value if owner == "P0_CAPTURE_ID=" + self.video.stem else None

    def start_part(self, origin):
        index = len(self.parts)
        suffix = f"-{index:03}" if index else ""
        remote = self.remote + suffix + ".mp4"
        self.parts.append(dict(remote=remote, origin=origin))
        self.spawn("screenrecord", f"screenrecord --time-limit {min(self.limit, NATIVE_LIMIT)} {remote}",
                   self.video.parent / f"screenrecord{suffix}.log")

    def start(self, pair):
        if type(self.limit) is not int or not 10 <= self.limit <= SESSION_LIMIT:
            raise ValueError(f"录制时限须为 10 到 {SESSION_LIMIT} 秒")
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
        self.prepare_visible_touches(pair)
        self.spawn("getevent", "getevent -lt " + self.node, self.video.parent / "getevent.raw")
        sample_bridge(self, pair, "before")
        pair["video_origin_device_ms"] = self.clock()  # Earliest possible first frame, conservative for end coverage.
        self.start_part(pair["video_origin_device_ms"])
        deadline = time.monotonic() + 12
        while time.monotonic() < deadline and not self.stop_requested():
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
                        if self.stop_requested():
                            break
                        if all(p.poll() is None for p in self.processes.values()):
                            return start
            time.sleep(.2)
        if self.stop_requested():
            raise ValueError("两路就绪前已收到停止请求")
        raise ValueError("未能核实录屏写入与目标触屏打开状态")

    def monitor(self, pair, announce):
        warned = False
        while True:
            if not self.stop_requested():
                time.sleep(.35)
            interrupted = self.stop_requested()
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
            video_exit = self.processes["screenrecord"].poll()
            if (self.limit > NATIVE_LIMIT and video_exit == 0 and not interrupted
                    and current - self.parts[-1]["origin"] >= NATIVE_LIMIT * 1000
                    and self.processes["getevent"].poll() is None):
                self.start_part(self.clock())
                if self.stop_requested():
                    pair["valid_device_ms"][1] = current
                    return ""
                continue
            if len(self.parts) > 1 and "ready_device_ms" not in self.parts[-1]:
                remote = self.parts[-1]["remote"]
                if self.shell("test -s " + remote + " && echo ready || echo pending") == "ready":
                    self.parts[-1]["ready_device_ms"] = self.clock()
            if any(p.poll() is not None for p in self.processes.values()):
                return "录屏或触屏采集意外中断"
            pair["valid_device_ms"][1] = current
            if interrupted:
                return ""

    def finish(self, pair):
        failures = []
        if "clock_bridge" in pair:
            sample_bridge(self, pair, "after")
        try:
            self.finish_processes(pair)
        except (RuntimeError, ValueError, OSError, subprocess.SubprocessError) as exc:
            failures.append(str(exc))
        finally:
            try:
                self.restore_visible_touches(pair)
            except (RuntimeError, ValueError, OSError, subprocess.SubprocessError) as exc:
                failures.append(str(exc))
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
                self.collect_parts(pair)
                # Only reclaim the files belonging to this randomly named, collected segment.
                if not failures:
                    self.shell("rm", "-f", *(part["remote"] for part in self.parts),
                               self.remote + ".getevent.pid", self.remote + ".screenrecord.pid")
            except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
                failures.append("保留设备材料 " + self.remote + "：" + str(exc))
        if failures:
            raise RuntimeError("；".join(failures))

    def collect_parts(self, pair):
        if len(self.parts) == 1:
            adb("-s", self.serial, "pull", self.parts[0]["remote"], str(self.video), timeout=180)
            return
        directory = self.video.parent / "parts"
        directory.mkdir()
        timeline = pair["video_parts"] = []
        playlist = []
        sources, tracks = [], []
        from .segmented_recording import track, seal
        for index, part in enumerate(self.parts):
            path = directory / f"{index:03}.mp4"
            adb("-s", self.serial, "pull", part["remote"], str(path), timeout=180)
            info = video_info(path, self.request, include_times=True)
            stamps = track(path, self.request)
            if stamps and (len(stamps) != len(info["times"]) or any(
                    abs((t-stamps[0])/1000 - (pts-info["first_pts_ms"])) > 2
                    for t,pts in zip(stamps,info["times"]))):
                raise ValueError("原片帧时钟与呈现时间不符")
            sources.append(path)
            tracks.append(stamps)
            origin = part["origin"]
            timeline.append(dict(file="parts/" + path.name, origin_device_ms=origin,
                                 ready_device_ms=part.get("ready_device_ms", origin if index == 0 else None),
                                 last_device_ms=origin + info["last_pts_ms"] - info["first_pts_ms"]))
        if any(tracks) and not all(tracks):
            raise ValueError("部分原片缺少设备帧时钟，不能封装同次完整时钟")
        for index, path in enumerate(sources):
            playlist.append(f"file '{path.name}'")
            if index + 1 < len(sources):
                if all(tracks):
                    if tracks[index+1][0] <= tracks[index][-1]:
                        raise ValueError("分段设备帧时钟重叠")
                    interval = (tracks[index+1][0] - tracks[index][0])/1000000
                else:
                    interval = (self.parts[index+1]["origin"]-self.parts[index]["origin"])/1000
                    if self.parts[index+1]["origin"] <= timeline[index]["last_device_ms"]:
                        raise ValueError("原片时间区间重叠，无法合成时间线")
                playlist.append(f"duration {interval:.6f}")
        manifest = directory / "timeline.ffconcat"
        manifest.write_text("\n".join(playlist) + "\n", encoding="ascii")
        subprocess.run([decoder(self.request), "-nostdin", "-v", "error", "-f", "concat", "-safe", "1",
                        "-i", manifest.name, "-map", "0:v:0", "-c", "copy", str(self.video.resolve())],
                       cwd=directory, check=True, timeout=300,
                       creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
        if all(tracks):
            times = seal(self.video, sources, tracks, timeline, self.request)
            if pair.get("clock_bridge") and pair.get("valid_device_ms"):
                from .frame_clock import frame_clock
                from math import ceil, floor
                try:
                    clock = frame_clock(self.video,pair,times,[],[],self.request)
                except ValueError as exc:
                    pair["segmented_clock_detail"] = str(exc)
                else:
                    for part in timeline:
                        first = part["first_frame"]
                        last = first+part["frame_count"]-1
                        first_covered = ceil(clock.origin+times[first]-clock.offset+clock.uncertainty)
                        if part["ready_device_ms"] is not None:
                            part["ready_device_ms"] = max(part["ready_device_ms"],first_covered)
                        part["last_device_ms"] = floor(clock.origin+times[last]-clock.offset-clock.uncertainty)
        # Check whole contact lifetimes, including a finger held across a capture gap.
        down = {}
        slot = 0
        for stamp, code, value in re.findall(
                r"\[\s*([\d.]+)\][^\n]*?\b(ABS_MT_SLOT|ABS_MT_TRACKING_ID)\s+(\w+)", pair["raw_getevent"]):
            if code == "ABS_MT_SLOT":
                slot = int(value, 16)
            elif int(value, 16) != 0xffffffff:
                down[slot] = round(float(stamp) * 1000)
            else:
                start = down.pop(slot, None)
                end = round(float(stamp) * 1000)
                if start is None or not any(p["ready_device_ms"] is not None
                                            and p["ready_device_ms"] <= start <= end <= p["last_device_ms"]
                                            for p in timeline):
                    raise ValueError("触点跨越录屏换段空档，原片已保留")


def set_terminal_title(title):
    if os.name == "nt":
        import ctypes
        ctypes.windll.kernel32.SetConsoleTitleW(title)  # The launcher created a console for this recording.


def log_terminal_events(events, path):
    while (entry := events.get()) is not None:
        try:
            with path.open("a", encoding="utf-8") as stream:
                stream.write(json.dumps(entry) + "\n")
        except OSError as exc:
            print(f"无法保存录制终端日志：{exc}", file=sys.stderr, flush=True)
        if entry["event"] == "sigint":
            print("已收到 Ctrl+C，正在收尾。请等待本窗口显示收件结果。", file=sys.stderr, flush=True)


def main():
    envelope = Path(sys.argv[1])
    recording_id = envelope.parent.name
    stage = "starting"
    stopped = False
    events = SimpleQueue()  # CPython supports reentrant put() from a Python signal handler.
    writer = Thread(target=log_terminal_events, args=(events, envelope.with_name("terminal-events.jsonl")), daemon=True)

    def emit(event):
        events.put(dict(recording_id=recording_id, utc=datetime.now(timezone.utc).isoformat(), event=event, stage=stage))

    def report_stage(name):
        nonlocal stage
        stage = name
        emit("stage")


    def request_stop(*_):
        nonlocal stopped
        stopped = True
        emit("sigint")  # Printing and filesystem I/O run outside the signal handler.

    writer.start()
    previous = signal.signal(signal.SIGINT, request_stop)
    try:
        report_stage("starting")
        set_terminal_title(f"Android P0 手录 {recording_id[:8]} · Ctrl+C 收件")
        try:
            options = json.loads(envelope.read_text("utf-8"))
            result = collect(options["request"], options["pilot"], envelope.parent, options["recording_id"],
                             stop_requested=lambda: stopped, report_stage=report_stage)
        except Exception as exc:
            video = envelope.with_name(recording_id + ".mp4")
            touch = envelope.with_name(recording_id + ".touch.json")
            result = dict(recording_id=recording_id, state="partial", reason=f"{type(exc).__name__}: {exc}",
                          video=str(video) if video.is_file() else None, touch=str(touch) if touch.is_file() else None)
        report_stage("writing_receipt")
        write_json(envelope.parent / "result.json", result)
        report_stage("finished")
    finally:
        signal.signal(signal.SIGINT, previous)
        events.put(None)
        writer.join()  # Drain the journal before displaying the final receipt.
    print(json.dumps(result, ensure_ascii=False, indent=2), flush=True)
    # Keep locations readable before Windows disposes of the dedicated console.
    if sys.stdin.isatty():
        try:
            input("收件结果已保存，按 Enter 关闭窗口。")
        except (KeyboardInterrupt, EOFError):
            pass


if __name__ == "__main__":
    main()
