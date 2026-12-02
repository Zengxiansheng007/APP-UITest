"""Map getevent uptime to MP4 presentation time using evidence from one recording."""
from dataclasses import dataclass
from math import ceil
import re
import struct
import subprocess

from .record_entry import FFMPEG_PROCESS_GROUP, decoder


BRIDGE_COMMAND = "cat /proc/uptime; dumpsys power | grep 'mLastWakeTime=' | sed -n '1p'; cat /proc/uptime"


def sample_bridge(capture, pair, phase):
    """Keep both raw elapsed reads around the uptime read, including failed attempts."""
    samples = pair.setdefault("clock_bridge", {})
    attempts = samples[phase] = []
    for _ in range(5):
        try:
            attempts.append(capture.shell(BRIDGE_COMMAND))
        except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
            attempts.append({"error": str(exc)})
            break  # Preserve the failure without delaying cleanup on a disconnected device.


def bounds(sample):
    if not isinstance(sample, str) or len(lines := sample.strip().splitlines()) != 3:
        raise ValueError("缺少同段前后设备时钟采样，可使用无业务副作用的首尾手点校准")
    elapsed = []
    for line in (lines[0], lines[2]):
        match = re.fullmatch(r"(\d+)\.(\d{2})\s+\d+\.\d+", line.strip())
        if not match:
            raise ValueError("设备时钟采样格式不支持")
        elapsed.append(int(match[1])*1000 + int(match[2])*10)
    power = re.fullmatch(r"\s*mLastWakeTime=(\d+) \((?:(\d+) ms ago|now)\)\s*", lines[1])
    if not power or elapsed[1] < elapsed[0]:
        raise ValueError("设备时钟采样无效")
    uptime = int(power[1]) + int(power[2] or 0)
    return uptime, elapsed[0]-uptime-1, elapsed[1]+10-uptime+1


def phase_samples(raw):
    samples = []
    for attempt in raw if isinstance(raw, list) else [raw]:
        try:
            samples.append(bounds(attempt))
        except ValueError:
            continue  # A noisy or incomplete attempt provides no bound.
    return samples


@dataclass(frozen=True)
class FrameClock:
    origin: float
    offset: float
    scale: float
    method: str
    uncertainty: float = 0

    def project(self, device_ms):
        return round(self.offset + (device_ms - self.origin)*self.scale)

    def error_bound(self, device_ms, observed_ms):
        center = self.offset + (device_ms-self.origin)*self.scale
        return ceil(abs(center-observed_ms) + self.uncertainty)


def track_clock(data, times, pair):
    count = len(times)
    if (len(data) != 20+count*8 or not data.startswith(b"#VV1NSC0PET1ME!#")
            or struct.unpack_from("<I", data, 16)[0] != count):
        raise ValueError("帧时钟轨道格式或帧数不支持，可使用无业务副作用的首尾手点校准")
    stamps = struct.unpack_from(f"<{count}Q", data, 20)
    if any(b < a for a,b in zip(stamps, stamps[1:])):
        raise ValueError("帧时钟时间倒退")
    residual = [pts-(stamp-stamps[0])/1000 for pts,stamp in zip(times, stamps)]
    if max(residual)-min(residual) > 3:
        raise ValueError("设备帧时钟与视频呈现时间不一致")
    bridge = pair.get("clock_bridge") or {}
    start, end = pair["valid_device_ms"]
    before = [lo for t,lo,hi in phase_samples(bridge.get("before")) if t <= start and hi >= 0]
    after = [hi for t,lo,hi in phase_samples(bridge.get("after")) if t >= end and hi >= 0]
    if not before or not after or start > end or max(before) > min(after):
        raise ValueError("设备时钟采样未包围本段触点或采样区间无效")
    # Elapsed-minus-uptime cannot decrease. Suspend between samples is covered by these outer bounds.
    low, high = max(before), min(after)
    left = max(0, low) + min(residual)
    right = high + max(residual)
    return FrameClock(stamps[0]/1000, (left+right)/2, 1, "winscope-elapsed-uptime",
                      (right-left)/2 + 1)  # Cover rounding of event and observed frame to ms.


def frame_clock(video, pair, times, contacts, anchors, request):
    if anchors and pair.get("video_parts"):
        raise ValueError("分段视频须按各段设备帧时钟校验，不支持跨段首尾拟合")
    if anchors:
        if (len(anchors) != 2 or [a["event_id"] for a in anchors] != [contacts[0]["event_id"],contacts[-1]["event_id"]]
                or contacts[-1]["start_ms"] <= contacts[0]["start_ms"]):
            raise ValueError("须用不同的首尾手点校准")
        if pair["evidence_kind"] == "live" and not all(a.get("no_business_effect") is True
                and isinstance(a.get("observation"), str) and a["observation"].strip() for a in anchors):
            raise ValueError("请记录首尾手点前后画面，并确认无业务副作用")
        i,j = (a["frame"] for a in anchors)
        if type(i) != int or type(j) != int or not 0 <= i < j < len(times):
            raise ValueError("首尾校准帧无效")
        origin = contacts[0]["start_ms"]
        return FrameClock(origin, times[i], (times[j]-times[i])/(contacts[-1]["start_ms"]-origin), "anchor-frames")
    if pair["evidence_kind"] == "simulated":
        return FrameClock(pair["video_origin_device_ms"], times[0], 1, "simulated-origin")
    if not pair.get("clock_bridge"):
        raise ValueError("缺少同段设备时钟桥，可使用无业务副作用的首尾手点校准")
    proc = subprocess.run([decoder(request), "-nostdin", "-v", "error", "-i", str(video),
                           "-map", "0:d:0", "-c", "copy", "-f", "data", "-"], capture_output=True, timeout=180,
                          creationflags=FFMPEG_PROCESS_GROUP)
    if proc.returncode:
        raise ValueError("视频缺少支持的设备帧时钟轨道，可使用无业务副作用的首尾手点校准")
    clock = track_clock(proc.stdout, times, pair)
    parts = pair.get("video_parts")
    if parts:
        cursor, spans = 0, []
        for part in parts:
            count = part.get("frame_count")
            if type(count) != int or count < 1 or part.get("first_frame") != cursor or cursor+count > len(times):
                raise ValueError("分段帧范围缺失或不连续")
            end = cursor+count-1
            if any(struct.unpack_from("<Q",proc.stdout,20+8*i)[0] != part.get(key)
                   for i,key in ((cursor,"first_elapsed_us"),(end,"last_elapsed_us"))):
                raise ValueError("分段时钟边界与成品数据轨不符")
            spans.append((clock.origin + times[cursor]-clock.offset+clock.uncertainty,
                          clock.origin + times[end]-clock.offset-clock.uncertainty))
            cursor += count
        if cursor != len(times) or any(not any(start <= c["start_ms"] <= c["end_ms"] <= end for start,end in spans)
                                       for c in contacts):
            raise ValueError("触点落入换段空档或超出可核验的分段时钟")
    return clock
