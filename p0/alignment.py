"""Align Linux type-B contacts with presentation timestamps from the same MP4."""
import hashlib
import json
from pathlib import Path
import re
import subprocess

from .record_entry import decoder
from .frame_clock import frame_clock


def public_input_value(description):
    """Resolve a literal or an explicitly labelled public value from the bound pilot."""
    marked = re.fullmatch(r"公开(?:编号|标识|测试数据|数据)(?:\s*[:：]\s*|\s+)(\S+)", description)
    if marked:
        return marked.group(1)
    # Never reinterpret an ambiguous declaration by searching for a matching substring.
    if re.match(r"公开(?:编号|标识|测试数据|数据)(?:\s|[:：]|$)", description):
        return ""
    return description  # Historical plain literals, including spaces, retain their exact value.


def coordinates(pair, raw_x, raw_y):
    axes = []
    for value, (lower, upper) in zip((raw_x, raw_y), (pair["x_range"], pair["y_range"])):
        if not lower <= value <= upper or lower >= upper:
            raise ValueError("触点超出原始坐标范围")
        axes.append((value - lower) / (upper - lower))
    u, v = axes
    rotation = pair["orientation"]
    if rotation not in range(4):
        raise ValueError("无法识别触屏方向")
    u, v = [(u, v), (v, 1-u), (1-u, 1-v), (1-v, u)][rotation]
    left, top, right, bottom = pair["active_rect"]
    width, height = pair["display_size"]
    if not (0 <= left < right <= width and 0 <= top < bottom <= height):
        raise ValueError("有效画面越界")
    vw, vh = pair["video"]["size"]
    return (round((left * vw / width) + u * ((right-left) * vw / width - 1)),
            round((top * vh / height) + v * ((bottom-top) * vh / height - 1)))


def read_contacts(pair):
    slots, contacts, changed, released = {}, [], set(), set()
    slot = 0
    previous = -1
    for stamp, code, value in re.findall(
            r"\[\s*([\d.]+)\][^\n]*?\b(ABS_MT_SLOT|ABS_MT_TRACKING_ID|ABS_MT_POSITION_[XY]|SYN_REPORT|SYN_DROPPED)\s+(\w+)",
            pair["raw_getevent"]):
        stamp = round(float(stamp)*1000)
        if stamp < previous or code == "SYN_DROPPED":
            raise ValueError("触点记录丢失或设备时间倒退")
        previous = stamp
        if code == "ABS_MT_SLOT":
            slot = int(value, 16)
            continue
        state = slots.setdefault(slot, {})
        if code == "ABS_MT_TRACKING_ID":
            tracking = int(value, 16)
            if tracking == 0xffffffff:
                released.add(slot)
            else:
                if "contact" in state:
                    raise ValueError("触点重复按下")
                contact = dict(event_id=f"T{len(contacts)+1:04d}", slot=slot, tracking_id=tracking,
                               start_ms=stamp, end_ms=None, points=[], calibration=False)
                contacts.append(contact)
                state["contact"] = contact
                changed.add(slot)
        elif code.startswith("ABS_MT_POSITION_"):
            state[code[-1]] = int(value, 16)
            changed.add(slot)
        elif code == "SYN_REPORT":
            for index in changed:
                current = slots[index]
                if "contact" in current:
                    if "X" not in current or "Y" not in current:
                        # Type B reports changes. A slot's initial absent axis is unknowable from this stream.
                        contact = current["contact"]
                        contact["review_reason"] = "该槽首次按下的原始坐标不完整，落点和手势待核"
                        contact.setdefault("partial_points", []).append(
                            dict(device_ms=stamp, raw_x=current.get("X"), raw_y=current.get("Y")))
                        continue
                    x, y = coordinates(pair, current["X"], current["Y"])
                    current["contact"]["points"].append(dict(device_ms=stamp, x=x, y=y,
                                                            raw_x=current["X"], raw_y=current["Y"]))
            for index in released:
                if "contact" not in slots[index]:
                    raise ValueError("触点释放缺少对应的按下记录")
                contact = slots[index].pop("contact")  # Both axis values persist for the next tracking ID.
                contact["end_ms"] = stamp
            changed.clear()
            released.clear()
    lo, hi = pair["valid_device_ms"]
    if changed or released or not contacts or any(c["end_ms"] is None or
            not lo <= c["start_ms"] <= c["end_ms"] <= hi for c in contacts):
        raise ValueError("触点接触不完整或超出有效区间")
    return contacts


# Identifiers printed by examples.handset_media. Geometry must also match the decoded blue borders.
SIM_CONTROLS = {
    "calibration": ("SYNC", [0,0,160,16]), "search": ("SEARCH", [4,20,156,56]),
    "left": ("PREV", [4,62,79,98]), "right": ("NEXT", [80,62,156,98]),
    "order": ("SIM-A001", [4,104,156,164]), "list": ("LIST", [4,168,156,238]),
}


def contains(bounds, xy):
    left, top, right, bottom = bounds
    return left <= xy[0] < right and top <= xy[1] < bottom


def red_markers(rgb, width):
    pixels = {i//3 for i in range(0, len(rgb), 3)
              if rgb[i] > 135 and rgb[i] > max(rgb[i+1], rgb[i+2]) + 60}
    centers = []
    while pixels:
        todo = [pixels.pop()]
        component = []
        while todo:
            i = todo.pop()
            component.append(i)
            near = pixels.intersection((i-1, i+1, i-width, i+width))
            pixels.difference_update(near)
            todo.extend(near)
        if len(component) >= 4:
            centers.append([round(sum(i % width for i in component)/len(component)),
                            round(sum(i // width for i in component)/len(component))])
    return sorted(centers)


def confirmed_controls(rgb):
    controls = {}
    for name, (label, bounds) in SIM_CONTROLS.items():
        left, top, right, bottom = bounds
        for x, y in ((left+1, top+1), (right-2, top+1), (left+1, bottom-2), (right-2, bottom-2)):
            i = 3 * (y*160 + x)
            if rgb[i+2] < max(rgb[i], rgb[i+1]) + 40:
                break
        else:
            controls[name] = (label, bounds)
    return controls


def observations(video, pair, request, *, decode_markers=True):
    simulated = pair["evidence_kind"] == "simulated"
    marker_mode = (decode_markers and simulated and pair["video"]["size"] == [160, 240] and
                   not request.get("observations", pair.get("observations")))
    command = [decoder(request), "-nostdin", "-xerror", "-copyts", "-i", str(video),
               "-map", "0:v:0", "-vf", "showinfo", "-an", "-vsync", "0"]
    if marker_mode:
        # Bound RGB memory for the specific simulated 4.6s release fixture.
        command += ["-frames:v", "201", "-pix_fmt", "rgb24", "-f", "rawvideo", "-"]
    else:
        command += ["-f", "null", "-"]
    proc = subprocess.run(command, capture_output=True, timeout=180)
    frames = re.findall(rb"\bn:\s*\d+\s+pts:\s*-?\d+\s+pts_time:([-\d.e+]+).*?\bs:(\d+)x(\d+)", proc.stderr)
    if (proc.returncode or not frames or len(frames) != pair["video"]["frame_count"] or
            any([int(w), int(h)] != pair["video"]["size"] for _, w, h in frames)):
        raise ValueError("视频帧或画面尺寸与录制原件不符")
    times = [round(float(t)*1000) for t, _, _ in frames]
    if times != sorted(times):
        raise ValueError("视频呈现时间倒退")
    markers = []
    if marker_mode:
        stride = 160 * 240 * 3
        if len(proc.stdout) != len(times)*stride:
            raise ValueError("模拟像素帧和呈现时间数量不同")
        for frame in range(len(times)):
            rgb = proc.stdout[frame*stride:(frame+1)*stride]
            for xy in red_markers(rgb, 160):
                for name, (label, bounds) in confirmed_controls(rgb).items():
                    if contains(bounds, xy):
                        markers.append(dict(frame=frame, observed_xy=xy, bounds=bounds, control=name, label=label))
                        break
    return times, markers, marker_mode


def marker_onsets(contacts, markers):
    """Associate ordered position changes, without consulting the projected clock."""
    if any(c.get("partial_points") for c in contacts):
        return {}  # An unknown onset breaks the ordered dot correspondence. Individual annotations still work.
    visual = []
    for marker in markers:
        xy = marker["observed_xy"]
        if visual and all(abs(a-b) <= 1 for a,b in zip(xy, visual[-1]["observed_xy"])):
            continue  # A stationary hold may paint the same dot at down and again near release.
        visual.append(marker)
    motions = []
    for c in contacts:
        last_xy = None
        for i, point in enumerate(c["points"]):
            xy = (point["x"], point["y"])
            if xy != last_xy:
                motions.append((point["device_ms"], c["event_id"], i))
            last_xy = xy
    if len(motions) != len(visual):
        return {}  # Missing or ambiguous dots require independent annotations.
    return {event: marker for (_, event, i), marker in zip(sorted(motions), visual) if i == 0}


def align(request, *, inspect_unmapped=False):
    video, touch = Path(request["video"]), Path(request["touch"])
    pair = json.loads(touch.read_text("utf-8"))
    recording = pair["recording_id"]
    if pair.get("schema") != "android-p0/touch-v1" or pair.get("state") != "complete":
        raise ValueError("需要同次完整触点原件")
    if video.name != pair["video"]["file"] or video.stem != recording or touch.name != recording + ".touch.json":
        raise ValueError("视频与触点录制编号不匹配")
    with video.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != pair["video"]["sha256"]:
            raise ValueError("视频原件摘要不符")
    contacts = read_contacts(pair)
    times, markers, auto = observations(video, pair, request)
    index = {c["event_id"]: c for c in contacts}
    anchors = request.get("anchors", pair.get("anchors", []))
    try:
        clock = frame_clock(video, pair, times, contacts, anchors, request)
    except ValueError as exc:
        if not inspect_unmapped or anchors or request.get("observations") or pair.get("observations"):
            raise
        # The pair and frame order are verified. No contact can yet be assigned to a frame.
        return dict(recording_id=recording, evidence_kind=pair["evidence_kind"], contacts=contacts,
                    frame_times_ms=times, video_size=pair["video"]["size"], checks=[], verified=False,
                    clock_method="unmapped", clock_reason=str(exc))
    calibration = {a["event_id"] for a in anchors}
    for c in contacts:
        c["video_interval_ms"] = [clock.project(c[key]) for key in ("start_ms", "end_ms")]
        for p in c["points"]:
            p["video_ms"] = clock.project(p["device_ms"])
    checks = []
    onsets = marker_onsets(contacts, markers) if auto else {}
    manual = request.get("observations", pair.get("observations", []))
    if len({o["event_id"] for o in manual}) != len(manual):
        raise ValueError("同一触点编号重复抽查")
    if any(o["event_id"] not in index for o in manual):
        raise ValueError("独立观察引用未知触点")
    if any(o["frame"] in {a["frame"] for a in anchors} or o["event_id"] in calibration for o in manual):
        raise ValueError("首尾校准手点和帧不可作为独立抽查")
    for c in contacts:
        event = c["event_id"]
        o = next((o for o in manual if o["event_id"] == event), None)
        if c.get("partial_points"):
            # Later coordinates cannot locate the original down. Keep this contact available for review.
            c["calibration"] = event in calibration
            if o is not None or auto:
                checks.append(dict(event_id=event, passed=False, reason=c["review_reason"]))
            continue
        p = c["points"][0]
        xy, mapped = [p["x"], p["y"]], p["video_ms"]
        if auto:
            o = onsets.get(event)
            if o and c in (contacts[0], contacts[-1]) and o["control"] == "calibration":
                calibration.add(event)
        c["calibration"] = event in calibration
        if c["calibration"]:
            continue
        if o is None:
            if auto:
                checks.append(dict(event_id=event, mapped_ms=mapped, passed=False, reason="缺少独立帧观察"))
            continue
        frame, bounds = o["frame"], o["bounds"]
        vw, vh = pair["video"]["size"]
        if not (0 <= frame < len(times) and 0 <= bounds[0] < bounds[2] <= vw and
                0 <= bounds[1] < bounds[3] <= vh and o["control"]):
            raise ValueError("观察帧号或控件边界无效")
        error = abs(mapped-times[frame])
        upper = clock.error_bound(p["device_ms"], times[frame]) if clock.uncertainty else error
        checks.append(dict(event_id=event, xy=xy, mapped_ms=mapped, observed_ms=times[frame],
                           observed_xy=o["observed_xy"], frame=frame, control=o["control"], bounds=bounds,
                           label=o.get("label", o["control"]), error_ms=error,
                           worst_error_ms=upper, passed=upper <= 100 and contains(bounds, xy) and contains(bounds, o["observed_xy"])))
        if "typed_input" in o:
            typed = o["typed_input"]
            if not isinstance(typed, dict):
                raise ValueError("输入观察须关联原帧与专用数据")
            before, after = typed.get("before_frame"), typed.get("after_frame")
            previous_end = max((other["video_interval_ms"][1] for other in contacts
                                if other["end_ms"] < c["start_ms"]), default=-1)
            next_start = min((other["video_interval_ms"][0] for other in contacts
                              if other["start_ms"] > c["end_ms"]), default=float("inf"))
            if (o["control"] not in ("keyboard-key", "ime-commit") or not checks[-1]["passed"]
                    or typed.get("public_test_data") is not True or typed.get("data_ref") != "试点数据"
                    or not isinstance(typed.get("field"), str) or not typed["field"].strip()
                    or not isinstance(typed.get("before_text"), str) or not o.get("label")
                    or typed["before_text"] + o["label"] != typed.get("after_text")
                    or not public_input_value(pair["pilot"]["data"]).startswith(typed["after_text"])
                    or type(before) != int or type(after) != int or not 0 <= before < frame < after < len(times)
                    or not previous_end <= times[before] < times[after] < next_start):
                raise ValueError("键入需由同次输入框前后原帧、可见按键及专用公开数据共同支持")
            checks[-1]["typed_input"] = {k:typed[k] for k in ("before_frame", "after_frame", "before_text",
                                                               "after_text", "data_ref", "field", "public_test_data")}
        if "reaction" in o:
            reaction = o["reaction"]
            if not isinstance(reaction, dict) or type(reaction.get("frame")) is not int:
                raise ValueError("页面反应需要引用原视频帧号")
            at = reaction["frame"]
            next_start = next((other["video_interval_ms"][0] for other in contacts
                               if other["start_ms"] > c["start_ms"]), None)
            if not (frame <= at < len(times)) or (next_start is not None and times[at] >= next_start):
                raise ValueError("页面反应帧超出该动作的观察时段")
            description = reaction.get("text")
            if not isinstance(description, str) or not description.strip():
                raise ValueError("请填写该帧可见的页面反应")
            checks[-1]["reaction"] = dict(frame=at, video_ms=times[at], text=description.strip())
    endpoints = {contacts[0]["event_id"], contacts[-1]["event_id"]}
    independent = any(c["event_id"] not in endpoints for c in checks)
    return dict(**({"frame_times_ms": times} if request.get("include_frame_times") else {}),
                recording_id=recording, evidence_kind=pair["evidence_kind"], contacts=contacts,
                calibration_ids=sorted(calibration), checks=checks,
                video_size=pair["video"]["size"], clock_method=clock.method, clock_uncertainty_ms=clock.uncertainty,
                verified=independent and all(c["passed"] for c in checks),
                observation_method="decoded-simulated-markers" if auto else "video-frame-annotations",
                label_source="simulated-layout" if auto else "video-frame-annotations")
