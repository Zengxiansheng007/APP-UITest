"""Drive the Windows terminal contract with a simulated console and ADB transport."""
from contextlib import redirect_stdout, redirect_stderr
import io
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import time
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from p0 import record_entry, record_live
from p0.public import invoke
from p0.frame_clock import BRIDGE_COMMAND


class TerminalTransport:
    """Only the two capture clients and their serial-scoped read/stop commands exist here."""

    node = "/dev/input/event7"
    serial = "MOCK-TRANSPORT"
    raw = (b"[ 10.200000] EV_ABS ABS_MT_TRACKING_ID 00000001\n"
           b"[ 10.300000] EV_ABS ABS_MT_TRACKING_ID ffffffff\n"
           b"[ 10.300000] EV_SYN SYN_REPORT 00000000\n")

    def __init__(self, video, fault):
        self.video = video
        self.fault = fault
        self.clock_reads = 0
        self.processes = {}
        self.signals = []
        self.removed = []
        self.touch_setting = "1"
        self.settings_writes = []

    def console(self, command, *, cwd, creationflags):
        assert command[:3] == [sys.executable, "-m", "p0.record_live"]
        assert creationflags == 0x10  # CREATE_NEW_CONSOLE
        assert Path(cwd, "p0/record_live.py").is_file()
        envelope = Path(command[3])
        self.recording = envelope.parent.name
        self.remote = "/data/local/tmp/p0-" + self.recording
        with patch.object(sys, "argv", [command[2], str(envelope)]), patch.object(sys, "stdin", io.StringIO()):
            record_live.main()
        return Mock()

    def spawn(self, args, *, stdout, stderr, creationflags):
        assert args[:4] == ["adb", "-s", self.serial, "exec-out"]
        assert creationflags == 0x200  # CREATE_NEW_PROCESS_GROUP shields the clients from console Ctrl+C.
        script = args[4]
        name = script.split(" && exec ")[1].split()[0]
        assert script.startswith(f"export P0_CAPTURE_ID={self.recording}; echo $$ > {self.remote}.{name}.pid")
        process = Mock()
        process.poll.return_value = None
        self.processes[name] = process
        if name == "getevent":
            assert script.endswith("getevent -lt " + self.node)
            stdout.write(self.raw)
            stdout.flush()
        elif name == "screenrecord":
            assert script.endswith(f"screenrecord --time-limit 10 {self.remote}.mp4")
        return process

    def adb(self, *args, timeout=None):
        assert args[:2] == ("-s", self.serial)
        if args[2] == "pull":
            assert args[3] == self.remote + ".mp4"
            shutil.copyfile(self.video, args[4])
            return b""
        assert args[2] == "shell"
        cmd = args[3:]
        if cmd == ("am", "get-current-user"):
            return b"10"
        if cmd[:3] == ("settings", "--user", "10"):
            if self.fault == "restore-disconnected" and self.clock_reads >= 3 and self.signals:
                raise RuntimeError("device offline")
            if self.fault == "read-denied":
                raise RuntimeError("permission denied")
            if cmd[3:] == ("get", "system", "show_touches"):
                return self.touch_setting.encode()
            self.settings_writes.append(cmd[3:])
            if self.fault == "write-denied":
                raise RuntimeError("permission denied")
            if cmd[3:6] == ("put", "system", "show_touches"):
                self.touch_setting = cmd[6]
            elif cmd[3:] == ("delete", "system", "show_touches"):
                self.touch_setting = "null"
            else:
                raise AssertionError(cmd)
            return b""
        if cmd == (BRIDGE_COMMAND,):
            if self.clock_reads:
                return b"31.50 0.00\nmLastWakeTime=11500 (now)\n31.50 0.00"
            return b"29.90 0.00\nmLastWakeTime=9900 (now)\n29.90 0.00"
        if cmd == ("dumpsys", "power"):
            self.clock_reads += 1
            if self.clock_reads >= 3 and self.fault == "exited":
                self.processes["getevent"].poll.return_value = 1
            age = [0, 100, 400, 500][min(self.clock_reads - 1, 3)]
            if self.fault == "delayed-first-frame" and self.clock_reads >= 3:
                age = 1300
            if self.fault == "limit" and self.clock_reads == 3:
                age = 10001
            return f" mLastWakeTime=10000 ({age} ms ago)".encode()
        if cmd == ("dumpsys", "input"):
            rotate = int(self.clock_reads >= 3 and self.fault == "rotation")
            return f"Viewport INTERNAL: displayId=0, orientation={rotate}, logicalFrame=[0, 0, 32, 64]".encode()
        if cmd == ("getevent", "-lp", self.node):
            if self.fault == "permission":
                raise RuntimeError("Permission denied")
            return b"INPUT_PROP_DIRECT\nABS_MT_POSITION_X min 0, max 99\nABS_MT_POSITION_Y min 0, max 99"
        if cmd[0].startswith("cat " + self.remote):
            return b"71" if ".getevent.pid" in cmd[0] else b"72"
        if cmd[0].startswith("cat /proc/"):
            if "/71/" in cmd[0]:
                return b"getevent\x00-lt\x00" + self.node.encode()
            return b"screenrecord\x00--time-limit\x0010\x00" + (self.remote + ".mp4").encode()
        if cmd[0].startswith("tr "):
            if self.fault == "foreign-owner" and self.clock_reads >= 3 and "/71/" in cmd[0]:
                return b""
            return ("P0_CAPTURE_ID=" + self.recording).encode()
        if cmd == ("ls", "-l", "/proc/71/fd"):
            return ("3 -> " + ("/dev/null" if self.fault == "wrong-fd" else self.node)).encode()
        if cmd[0].startswith("test -s"):
            if self.fault == "early-stop":
                signal.getsignal(signal.SIGINT)(signal.SIGINT, None)
            return b"pending" if self.fault == "empty-video" else b"ready"
        if cmd[0] == "kill":
            self.signals.append(cmd[1:])
            return b""
        if cmd[0] == "rm":
            self.removed.extend(cmd[2:])
            return b""
        raise AssertionError(cmd)


def run_windows_console_fixture():
    """Run the release worker in its own Win32 console with only its Android transport simulated."""
    import ctypes
    envelope = Path(sys.argv[1])
    transport = TerminalTransport(envelope.parents[2] / "synthetic.mp4", None)
    transport.recording = envelope.parent.name
    transport.remote = "/data/local/tmp/p0-" + transport.recording
    decoder_probe = record_entry.video_info
    real_sleep = time.sleep
    sent = []

    def ctrl_c(phase):
        title = ctypes.create_unicode_buffer(256)
        ctypes.windll.kernel32.GetConsoleTitleW(title, len(title))
        assert transport.recording[:8] in title.value, title.value
        if not ctypes.windll.kernel32.GenerateConsoleCtrlEvent(0, 0):  # CTRL_C_EVENT, this console only.
            raise ctypes.WinError()
        journal = envelope.with_name("terminal-events.jsonl")
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            lines = journal.read_bytes().split(b"\n")[:-1] if journal.exists() else []
            if sum(json.loads(line)["event"] == "sigint" for line in lines) > len(sent):
                break
            real_sleep(.02)  # Windows delivers the control event asynchronously.
        else:
            raise AssertionError("Stop event was not persisted during capture")
        assert not envelope.with_name("result.json").exists()
        sent.append(phase)

    def tick(seconds):
        if seconds == .35 and not sent:
            ctrl_c("ready")
        else:
            real_sleep(seconds)

    def decode(path, request, **options):
        if request.get("repeat_stop"):
            ctrl_c("sealing")
        return decoder_probe(path, request, **options)

    with (patch.object(record_live, "subprocess", SimpleNamespace(
              Popen=transport.spawn, CREATE_NEW_PROCESS_GROUP=subprocess.CREATE_NEW_PROCESS_GROUP,
              list2cmdline=subprocess.list2cmdline, SubprocessError=subprocess.SubprocessError)),
          patch.object(record_live, "adb", transport.adb),
          patch.object(record_live, "time", SimpleNamespace(sleep=tick, monotonic=time.monotonic)),
          patch.object(record_entry, "video_info", decode)):
        record_live.main()
    print(json.dumps(sent))


class TerminalCaptureTest(unittest.TestCase):
    @unittest.skipUnless(os.name == "nt", "requires an isolated Win32 console")
    def test_windows_control_events_publish_receipt(self):
        real_spawn = subprocess.Popen
        ffmpeg = record_entry.decoder({})
        with TemporaryDirectory() as root:
            root = Path(root)
            subprocess.run([ffmpeg, "-loglevel", "error", "-f", "lavfi", "-i",
                            "color=size=32x64:duration=1:rate=25", str(root / "synthetic.mp4")], check=True)
            (root / "pilot.json").write_text(json.dumps(dict(serial=TerminalTransport.serial, evidence_kind="live")))

            def launch(command, *, cwd, creationflags):
                self.assertEqual(command[:3], [sys.executable, "-m", "p0.record_live"])
                self.assertEqual(creationflags, subprocess.CREATE_NEW_CONSOLE)
                startup = subprocess.STARTUPINFO()
                startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW  # Keep the fixture console hidden.
                startup.wShowWindow = subprocess.SW_HIDE
                fixture = ("import sys; sys.path.insert(0,'tests'); "
                           "from test_record_terminal import run_windows_console_fixture; run_windows_console_fixture()")
                return real_spawn([sys.executable, "-c", fixture, command[-1]], cwd=cwd, creationflags=creationflags,
                                  startupinfo=startup, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                  stderr=subprocess.STDOUT)

            for repeat, damaged in ((False, False), (True, False), (True, True)):
                with self.subTest(repeat=repeat, damaged=damaged):
                    if damaged:
                        (root / "synthetic.mp4").write_bytes(b"truncated capture")
                    children = []
                    def spawn(*args, **kwargs):
                        children.append(launch(*args, **kwargs))
                        return children[-1]
                    with patch.object(record_entry, "subprocess", SimpleNamespace(
                            Popen=spawn, CREATE_NEW_CONSOLE=subprocess.CREATE_NEW_CONSOLE)):
                        result = invoke("app-record", dict(root=str(root), evidence_kind="live", mode="finger",
                                        manual_requested=True, device_path=TerminalTransport.node, time_limit_s=10,
                                        ffmpeg=ffmpeg, repeat_stop=repeat))["result"]
                    child, = children
                    try:
                        output = child.communicate(timeout=25)[0]
                    finally:
                        if child.poll() is None:
                            child.kill()
                            child.communicate()
                    self.assertEqual(child.returncode, 0, output)
                    expected = ["ready", "sealing"] if repeat else ["ready"]
                    self.assertIn(b"Ctrl+C", output)
                    events = [json.loads(line) for line in Path(result["terminal_log"]).read_text("utf-8").splitlines()]
                    signals = [e["stage"] for e in events if e["event"] == "sigint"]
                    self.assertEqual(signals, ["recording", "validating"] if repeat else ["recording"])
                    self.assertEqual([e["stage"] for e in events if e["event"] == "stage"],
                                     ["starting", "recording", "stopping", "validating", "writing_receipt", "finished"])
                    self.assertTrue(output.rstrip().endswith(json.dumps(expected).encode()), output)
                    receipt = json.loads(Path(result["result"]).read_text("utf-8"))
                    self.assertEqual(receipt["state"], "partial" if damaged else "complete", receipt)
                    self.assertTrue(Path(receipt["video"]).is_file())
                    pair = json.loads(Path(receipt["touch"]).read_text("utf-8"))
                    self.assertEqual(pair["state"], receipt["state"])
                    self.assertEqual(pair["raw_getevent"], TerminalTransport.raw.decode())
                    if damaged:
                        self.assertIn("解码", receipt["reason"])
                    else:
                        self.assertEqual((pair["last_touch_device_ms"], pair["video"]["frame_count"]), (10300, 25))

    def test_public_console_with_fake_serial_owned_processes(self):
        real_video_info = record_entry.video_info
        def verify_after_stop(path, request, **options):
            if fault == "repeat-stop":
                signal.getsignal(signal.SIGINT)(signal.SIGINT, None)  # Ctrl+C during post-stop validation.
            return real_video_info(path, request, **options)

        ffmpeg = record_entry.decoder({})
        with TemporaryDirectory() as root:
            root = Path(root)
            source = root / "synthetic.mp4"
            subprocess.run([ffmpeg, "-loglevel", "error", "-f", "lavfi", "-i",
                            "color=size=32x64:duration=1:rate=25", str(source)], check=True)
            (root / "pilot.json").write_text(json.dumps(dict(serial=TerminalTransport.serial, evidence_kind="live")))
            from clock_media import metadata_video
            delayed = root / "delayed.mp4"
            metadata_video(source, delayed, [30800000+i*40000 for i in range(25)])
            for fault in (None, "repeat-stop", "delayed-first-frame", "permission", "wrong-fd", "empty-video", "early-stop", "rotation", "limit",
                          "exited", "foreign-owner", "no-consent", "read-denied", "write-denied", "restore-disconnected"):
                with self.subTest(fault=fault):
                    transport = TerminalTransport(delayed if fault == "delayed-first-frame" else source, fault)
                    if fault == "delayed-first-frame":
                        transport.raw = transport.raw.replace(b"10.200", b"11.100").replace(b"10.300", b"11.200")
                    old = {None: "0", "early-stop": "null", "no-consent": "0", "write-denied": "null",
                           "restore-disconnected": "0"}.get(fault, "1")
                    transport.touch_setting = old
                    entry_proc = SimpleNamespace(Popen=transport.console, CREATE_NEW_CONSOLE=0x10,
                                                 run=subprocess.run, SubprocessError=subprocess.SubprocessError)
                    native_proc = SimpleNamespace(Popen=transport.spawn, CREATE_NEW_PROCESS_GROUP=0x200,
                                                  list2cmdline=subprocess.list2cmdline, SubprocessError=subprocess.SubprocessError)
                    # Drive the real SIGINT handler from a synthetic console tick after both streams are ready.
                    def tick(seconds):
                        if seconds == .35:
                            signal.getsignal(signal.SIGINT)(signal.SIGINT, None)

                    old_handler = signal.getsignal(signal.SIGINT)
                    output = io.StringIO()
                    request = dict(root=str(root), evidence_kind="live", mode="finger", manual_requested=True,
                                   device_path=transport.node, time_limit_s=10, ffmpeg=ffmpeg)
                    if fault != "no-consent" and old != "1":
                        request["allow_temporary_show_touches"] = True
                    with (patch.object(record_entry, "subprocess", entry_proc),
                          patch.object(record_entry, "video_info", verify_after_stop),
                          patch.object(record_entry, "os", SimpleNamespace(name="nt", environ=os.environ)),
                          patch.object(record_live, "subprocess", native_proc),
                          patch.object(record_live, "set_terminal_title"),
                          patch.object(record_live, "adb", transport.adb),
                          patch.object(record_live, "time", SimpleNamespace(sleep=tick,
                                       monotonic=Mock(side_effect=[0, 1, 14]))),
                          redirect_stdout(output), redirect_stderr(output)):
                        launched = invoke("app-record", request)["result"]
                    self.assertEqual("starting", launched["state"])
                    result = json.loads(Path(launched["result"]).read_text("utf-8"))
                    pair = json.loads(Path(launched["touch"]).read_text("utf-8"))
                    self.assertEqual(launched["recording_id"], result["recording_id"])
                    before_spawn = fault in ("permission", "no-consent", "read-denied", "write-denied")
                    ready = not before_spawn and fault not in ("wrong-fd", "empty-video", "early-stop")
                    self.assertEqual(ready, result["ready"])
                    self.assertEqual(ready, "可以开始" in output.getvalue())
                    self.assertEqual("complete" if fault in (None, "repeat-stop", "delayed-first-frame") else "partial", result["state"], result)
                    self.assertIs(old_handler, signal.getsignal(signal.SIGINT))
                    events = [json.loads(line) for line in Path(launched["terminal_log"]).read_text("utf-8").splitlines()]
                    received = [e["stage"] for e in events if e["event"] == "sigint"]
                    if fault == "early-stop":
                        self.assertEqual(received, ["starting"])
                    if before_spawn:
                        self.assertEqual(received, [])
                    if received:
                        self.assertIn("已收到 Ctrl+C", output.getvalue())
                    if fault == "restore-disconnected":
                        self.assertIn("重连原设备后执行", result["reason"])
                        self.assertIn("--user 10 put system show_touches 0", result["reason"])
                        self.assertFalse(pair["show_touches"]["restored"])
                    else:
                        self.assertEqual(old, transport.touch_setting)
                    if fault in (None, "early-stop"):
                        self.assertTrue(pair["show_touches"]["restored"])
                        restore = ("put", "system", "show_touches", "0") if old == "0" else (
                            "delete", "system", "show_touches")
                        self.assertEqual([("put", "system", "show_touches", "1"), restore], transport.settings_writes)
                    if fault == "no-consent" or old == "1":
                        self.assertFalse(transport.settings_writes)
                    if before_spawn:
                        self.assertFalse(transport.processes)
                        self.assertIsNone(pair["valid_device_ms"])
                        if fault != "permission":
                            self.assertIn("显示点按操作", result["reason"])
                        continue
                    self.assertEqual(transport.raw.decode(), pair["raw_getevent"])
                    self.assertEqual(25, pair["video"]["frame_count"])
                    signals = [("-2", "72")]
                    if fault not in ("foreign-owner", "exited"):
                        signals.append(("-15", "71"))
                    self.assertEqual(signals, transport.signals)
                    for process in transport.processes.values():
                        process.wait.assert_called()
                    if fault == "foreign-owner":
                        self.assertIn("归属", result["reason"])
                        self.assertFalse(transport.removed)
                    else:
                        self.assertEqual([transport.remote + ext for ext in (".mp4", ".getevent.pid",
                                                                             ".screenrecord.pid")], transport.removed)
                    if fault in (None, "repeat-stop"):
                        self.assertEqual([10100, 10400], pair["valid_device_ms"])
                        self.assertEqual(10300, pair["last_touch_device_ms"])
                    elif fault == "delayed-first-frame":
                        self.assertEqual([len(pair["clock_bridge"][phase]) for phase in ("before","after")], [5,5])
                        self.assertEqual(pair["video_coverage_method"], "winscope-elapsed-uptime")
                        self.assertEqual(pair["last_touch_device_ms"], 11200)
                        self.assertEqual(pair["valid_device_ms"], [10802,11300])
                    elif ready:
                        message = {"rotation": "方向", "limit": "上限", "exited": "中断", "foreign-owner": "归属",
                                   "restore-disconnected": "恢复"}
                        self.assertIn(message[fault], result["reason"])
