"""Coordinate a single serial-bound recording from readiness to sealed originals."""
import hashlib
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import uuid

from .device import load_pilot
from tempfile import NamedTemporaryFile


def write_json(path, value):
    # Keep temporary names short enough for Windows package sandboxes.
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        json.dump(value, stream, ensure_ascii=False, indent=2)
    try:
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def decoder(request):
    executable = request.get("ffmpeg") or os.environ.get("P0_FFMPEG") or shutil.which("ffmpeg")
    if not executable:
        raise ValueError("需要已安装的 FFmpeg 逐帧验证视频，请指定 ffmpeg 路径")
    return executable


FFMPEG_PROCESS_GROUP = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)


def video_info(video, request, include_times=False, *, keep_prefix=False):
    # Decode all frames. Container duration alone can outlive the last decodable frame.
    proc = subprocess.run([decoder(request), "-nostdin", "-xerror", "-loglevel", "level+info", "-i", str(video), "-map",
                           "0:v:0", "-vf", "showinfo=checksum=0", "-an", "-vsync", "0",
                           "-enc_time_base", "-1", "-f", "null", "-"],  # Preserve variable-rate source timestamps at the null muxer.
                          capture_output=True, timeout=180, creationflags=FFMPEG_PROCESS_GROUP)
    output = proc.stderr.decode("utf-8", "replace")
    prefix = re.split(r"\[(?:error|fatal|panic)\]", output, maxsplit=1)[0]
    decode_error = bool(proc.returncode or len(prefix) != len(output))
    frames = re.findall(r"\bn:\s*\d+\s+pts:\s*-?\d+\s+pts_time:([-\d.e+]+).*?\bs:(\d+)x(\d+)", prefix)
    if (decode_error and not keep_prefix) or not frames:
        raise ValueError("MP4 画面不能完整解码")
    first, last = frames[0], frames[-1]
    return dict(**({"times": [round(float(f[0])*1000) for f in frames]} if include_times else {}),
                **({"decode_error": "MP4 画面未完整解码，仅保留首次错误前的可播放范围"} if decode_error else {}),
                first_pts_ms=round(float(first[0])*1000), last_pts_ms=round(float(last[0])*1000),
                frame_count=len(frames), size=[int(first[1]), int(first[2])])


def last_release(raw):
    active = set()
    slot = 0
    last = None
    release = False
    for stamp, label, value in re.findall(
            r"\[\s*(\d+\.\d+)\][^\n]*?\b(ABS_MT_SLOT|ABS_MT_TRACKING_ID|SYN_REPORT)\s+(\w+)", raw):
        if label == "ABS_MT_SLOT":
            slot = int(value, 16)
        elif label == "ABS_MT_TRACKING_ID":
            if int(value, 16) == 0xffffffff:
                if slot not in active:
                    raise ValueError("触点抬起缺少同段按下记录")
                active.remove(slot)
                release = True
            else:
                active.add(slot)
        elif release:
            last = round(float(stamp)*1000)
            release = False
    if active or release or last is None:
        raise ValueError("触点缺少完整末次抬起及同步报告")
    return last


class Simulation:
    def __init__(self, request, video):
        self.options = request["simulation"]
        self.video = video

    def start(self, pair):
        o = self.options
        if o.get("serial", pair["serial"]) != pair["serial"]:
            raise ValueError("模拟样本与试点设备不同")
        if o.get("fault") == "permission":
            raise ValueError("目标触屏读取权限不足")
        if not Path(o["getevent"]).is_file():
            raise ValueError("目标触屏流缺失")
        if o["orientation"] not in (0, 1, 2, 3) or o["duration_ms"] <= 0:
            raise ValueError("模拟方向或时限无效")
        if len(o["display_size"]) != 2 or min(o["display_size"]) < 1:
            raise ValueError("模拟显示区域无效")
        for axis in (o["x_range"], o["y_range"]):
            if len(axis) != 2 or axis[0] >= axis[1]:
                raise ValueError("模拟触屏坐标范围无效")
        shutil.copyfile(o["video"], self.video)
        pair.update(device_path="/dev/input/event1", orientation=o["orientation"],
                    display_size=o["display_size"], x_range=o["x_range"], y_range=o["y_range"],
                    active_rect=o.get("active_rect", [0, 0, *o["display_size"]]),
                    video_origin_device_ms=o["start_device_ms"], anchors=o.get("anchors", []))
        return o["start_device_ms"]

    def monitor(self, pair, announce):
        o = self.options
        fault = o.get("fault")
        if fault == "limit":
            announce("接近单段上限，请准备结束")
        pair["valid_device_ms"][1] += o["duration_ms"]
        reasons = dict(limit="达到单段上限", rotation="显示方向变化", interruption="采集意外中断")
        if fault and fault not in reasons:
            raise ValueError("未知模拟故障")
        return reasons.get(fault, "")

    def finish(self, pair):
        if pair["ready"]:
            pair["raw_getevent"] = Path(self.options["getevent"]).read_text("utf-8")


def collect(request, pilot, directory, recording_id, *, stop_requested=lambda: False, report_stage=lambda name: None):
    video = directory / (recording_id + ".mp4")
    touch = directory / (recording_id + ".touch.json")
    pilot_file = Path(request["root"]).resolve() / "pilot.json"
    pilot_bytes = pilot_file.read_bytes()
    if json.loads(pilot_bytes) != pilot:
        raise ValueError("试点已变化，须重新核对本段绑定")
    pair = dict(schema="android-p0/touch-v1", recording_id=recording_id, evidence_kind=request["evidence_kind"],
                serial=pilot["serial"], pilot_sha256=hashlib.sha256(pilot_bytes).hexdigest(),
                pilot={k:pilot.get(k) for k in ("package","version","apk_sha256","goal","role","start_state","data","success")},
                state="partial", ready=False, valid_device_ms=None, video=None, raw_getevent="", anchors=[],
                started_utc=datetime.now(timezone.utc).isoformat(), notices=[], reason="采集尚未完成")
    video_end = None
    previous_end = None
    if "goals" in pilot:
        pair["pilot"]["goals"] = pilot["goals"]  # Preserve optional goal boundaries in the two-file recording.
    if request.get("previous_touch"):
        previous_path = Path(request["previous_touch"]).resolve(strict=True)
        if previous_path.parent.parent != directory.parent.resolve():
            raise ValueError("上一段触点必须来自同一试点录制目录")
        previous = json.loads(previous_path.read_text(encoding="utf-8"))
        if (previous.get("schema") != pair["schema"] or previous.get("serial") != pair["serial"]
                or previous.get("pilot_sha256") != pair["pilot_sha256"]
                or previous_path.name != str(previous.get("recording_id")) + ".touch.json"):
            raise ValueError("上一段编号、设备或试点绑定不符")
        previous_end = (previous.get("valid_device_ms") or [None, None])[1]
        pair["previous_segment"] = dict(recording_id=previous["recording_id"], reason=previous["reason"],
                                        previous_end_ms=previous_end, gap_ms=None)
    write_json(touch, pair)

    def announce(message):
        pair["notices"].append(message)
        print(message, file=sys.stderr, flush=True)

    if request["evidence_kind"] == "simulated":
        backend = Simulation(request, video)
    else:
        from .record_live import AndroidCapture
        backend = AndroidCapture(request, video, pilot["serial"], stop_requested)
    reason = ""
    try:
        if stop_requested():
            raise ValueError("两路就绪前已收到停止请求")
        start = backend.start(pair)
        pair.update(ready=True, valid_device_ms=[start, start])
        if previous_end is not None and start >= previous_end:
            pair["previous_segment"]["gap_ms"] = start - previous_end
        write_json(touch, pair)
        report_stage("recording")
        announce("视频和目标触屏均已就绪，可以开始。结束后在本终端按 Ctrl+C。")
        reason = backend.monitor(pair, announce)
    except (KeyboardInterrupt, OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
        reason = str(exc) or "采集意外中断"
    finally:
        try:
            report_stage("stopping")
            backend.finish(pair)
        except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
            reason = (reason + " " + str(exc)).strip()
    try:
        report_stage("validating")
        if video.is_file():
            with video.open("rb") as stream:
                digest = hashlib.file_digest(stream, "sha256").hexdigest()
            pair["video"] = dict(file=video.name, sha256=digest)
            info = video_info(video, request, include_times=True)
            times = info.pop("times")
            info["duration_ms"] = info["last_pts_ms"] - info["first_pts_ms"]
            pair["video"].update(info)
            if pair["valid_device_ms"]:
                start, end = pair["valid_device_ms"]
                video_end = pair["video_origin_device_ms"] + info["duration_ms"]
                if pair["evidence_kind"] == "live":
                    from .frame_clock import frame_clock
                    # The prelaunch reading bounds end coverage only. It cannot map a touch to a frame.
                    pair["video_coverage_method"] = "prelaunch-conservative-end"
                    try:
                        clock = frame_clock(video, pair, times, [], [], request)
                    except ValueError as exc:
                        pair["video_coverage_detail"] = str(exc)
                    else:
                        from math import floor, ceil
                        start = max(start, ceil(clock.origin + times[0] - clock.offset + clock.uncertainty))
                        video_end = floor(clock.origin + times[-1] - clock.offset - clock.uncertainty)
                        pair["video_coverage_method"] = clock.method
                pair["valid_device_ms"] = [start, min(end, video_end)] if min(end, video_end) >= start else None
        if pair["ready"] and not reason:
            last = last_release(pair["raw_getevent"])
            if video_end is None or last > video_end:
                raise ValueError("末次触点缺少对应的可播放画面")
            if not pair["valid_device_ms"] or not pair["valid_device_ms"][0] <= last <= pair["valid_device_ms"][1]:
                raise ValueError("末次触点超出有效区间")
            pair["last_touch_device_ms"] = last
            pair["state"] = "complete"
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
        reason = (reason + " " + str(exc)).strip()
    pair["reason"] = reason
    pair["ended_utc"] = datetime.now(timezone.utc).isoformat()
    write_json(touch, pair)
    return dict(recording_id=recording_id, state=pair["state"], ready=pair["ready"], reason=reason,
                video=str(video) if video.is_file() else None, touch=str(touch), notices=pair["notices"])


def run(request):
    if request.get("action") == "gestures":
        from .gestures import gestures
        return gestures(request)
    if request.get("action") == "align":
        from .alignment import align
        return align(request)
    if request.get("mode") == "computer":
        from .computer_entry import run as computer_run
        return computer_run(request)
    if request.get("mode") != "finger" or request.get("evidence_kind") not in ("simulated", "live"):
        raise ValueError("请选择 finger/computer 模式和模拟或真机来源")
    root = Path(request["root"]).resolve()
    pilot = load_pilot(root)
    if pilot.get("evidence_kind", "live") != request["evidence_kind"]:
        raise ValueError("模拟与真机试点需要分别绑定")
    live = request["evidence_kind"] == "live"
    if live and (os.name != "nt" or request.get("manual_requested") is not True):
        raise ValueError("真机手录须由工程师明确要求在 Windows 可见终端启动")
    recording_id = uuid.uuid4().hex
    directory = root / "recordings" / recording_id
    directory.mkdir(parents=True)
    if live:
        if not re.fullmatch(r"/dev/input/event\d+", request.get("device_path", "")):
            raise ValueError("请指定本机目标触摸屏的 /dev/input/eventN")
        decoder(request)
        # Create a console even when the caller is the GUI or a hidden automation shell.
        envelope = directory / "terminal-request.json"
        write_json(envelope, dict(request=request, pilot=pilot, recording_id=recording_id))
        subprocess.Popen([sys.executable, "-m", "p0.record_live", str(envelope)],
                         cwd=Path(__file__).resolve().parent.parent, creationflags=subprocess.CREATE_NEW_CONSOLE)
        return dict(state="starting", recording_id=recording_id, result=str(directory / "result.json"),
                    terminal_log=str(directory / "terminal-events.jsonl"),
                    touch=str(directory / (recording_id + ".touch.json")))
    return collect(request, pilot, directory, recording_id)
