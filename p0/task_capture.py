"""Archive one step observation from the local Appium MCP session."""
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
from tempfile import NamedTemporaryFile
import xml.etree.ElementTree as ET

from .exploration import load_json, save_json
from .explore_entry import PREFIX, payload
from .step_originals import screenshot_bytes
from .record_entry import decoder, video_info
from .prepare_entry import validate_screenshot
from .device import apk_digest


def now():
    return datetime.now(timezone.utc).isoformat()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def json_bytes(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()


def location(folder, identity):
    required = ("task_id", "case_id", "step_id", "attempt_id", "sessionId", "device")
    if any(not identity.get(key) for key in required) or identity["task_id"] != folder.name:
        raise ValueError("观察必须绑定本任务、设备、会话、用例或目标、步骤与尝试")
    path = folder / "captures" / digest(json_bytes(identity))[:32]
    if path.resolve() != path:
        raise ValueError("观察目录超出任务")
    path.mkdir(parents=True, exist_ok=True)
    return path


def check_event_identity(identity, event):
    for key in ("sessionId", "device", "task_id", "step_id", "attempt_id", "case_id"):
        if key in event and event[key] != identity[key]:
            raise ValueError("现场回执与任务绑定身份不符：" + key)


def archive(folder, directory, name, data, source, at):
    path = directory / name
    if path.resolve() != path:
        raise ValueError("原件路径超出任务")
    if path.exists():
        if path.read_bytes() != data:
            raise ValueError("同一次观察原件发生变化")
    else:
        with NamedTemporaryFile(dir=directory, delete=False) as stream:
            temporary = Path(stream.name)
            try:
                stream.write(data)
            except BaseException:
                stream.close()
                temporary.unlink(missing_ok=True)
                raise
        try:
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)
    return dict(path=path.relative_to(folder).as_posix(), sha256=digest(data), source=source, observed_at=at)


def archive_video(folder, directory, source, at):
    target = directory / "screen.mp4"
    if target.resolve() != target:
        raise ValueError("录屏原件路径超出任务")
    if target.exists():
        if apk_digest(target) != apk_digest(source):
            raise ValueError("同次录屏原件已变化")
    else:
        with NamedTemporaryFile(dir=directory, delete=False) as stream:
            temporary = Path(stream.name)
        try:
            shutil.copyfile(source, temporary)
            temporary.replace(target)
        finally:
            temporary.unlink(missing_ok=True)
    return dict(path=target.relative_to(folder).as_posix(), sha256=apk_digest(target),
                source="Appium MCP", observed_at=at)


def raw_tree(receipt):
    value = payload(receipt, dict(tool=PREFIX + "appium_get_page_source"))
    if isinstance(value, dict):
        value = value.get("source")
    if not isinstance(value, str):
        raise ValueError("缺少原始 XML")
    ET.fromstring(value)
    return value.encode("utf-8")


def recording_segment(folder, identity, event):
    """Persist start before proceeding. On stop, archive the MP4 and measure its decodable interval."""
    check_event_identity(identity, event)
    folder = Path(folder).resolve(strict=True)
    directory = location(folder, identity)
    with closing(sqlite3.connect(directory / "lock.db")) as lock, lock:
        lock.execute("BEGIN IMMEDIATE")
        record = directory / "segment.json"
        at = event.get("observed_at") or now()
        if datetime.fromisoformat(at).tzinfo is None:
            raise ValueError("录像时刻应包含时区")
        phase = event["action"]
        receipt = event["receipt"]
        if phase == "start":
            if record.exists():
                return load_json(record)
            ref = archive(folder, directory, "record-start.json", json_bytes(receipt), "Appium MCP", at)
            failed = receipt.get("isError")
            state = dict(identity=identity, started_at=at, start_receipt=ref,
                         status="gap" if failed else "recording",
                         reason="录屏启动失败" if failed else "尚无可核验的停止回执和原片")
        elif phase == "stop":
            state = load_json(record)
            if state["status"] != "recording":
                return state
            state["stop_receipt"] = archive(folder, directory, "record-stop.json", json_bytes(receipt), "Appium MCP", at)
            state.update(stopped_at=at, status="gap")
            try:
                value = payload(receipt, dict(tool=PREFIX + "appium_screen_recording"))
                if isinstance(value, dict):
                    value = value.get("recording", value)
                    if isinstance(value, dict):
                        value = value.get("filepath") or value.get("path") or value.get("filePath")
                if not isinstance(value, str):
                    raise ValueError("缺少录屏 MP4 路径")
                match = re.search(r'([A-Za-z]:[\\/][^\r\n"]+?\.mp4|/[^\r\n"]+?\.mp4)(?:\s|$|")', value, re.I)
                source = Path(match[1] if match else value)
                if not source.is_absolute() or source.suffix.lower() != ".mp4":
                    raise ValueError("录屏回执未给出本次 MP4 绝对路径")
                video = archive_video(folder, directory, source, at)
                state["video"] = video
                info = video_info(directory / "screen.mp4", {}, include_times=True, keep_prefix=True)
                video.update(coverage_start_s=info["first_pts_ms"] / 1000, coverage_end_s=info["last_pts_ms"] / 1000)
                state["frame_times"] = archive(folder, directory, "frame-times.json", json_bytes(info["times"]),
                                               "解码帧 PTS（毫秒）", at)
                reason = info.get("decode_error") or event.get("interruption_reason") or ""
                state.update(status="partial" if reason else "saved", reason=reason)
            except (RuntimeError, ValueError, OSError, subprocess.TimeoutExpired) as exc:
                state["reason"] = str(exc)
        else:
            raise ValueError("录屏动作应为 start 或 stop")
        save_json(record, state)
        return state


def capture_observation(folder, identity, event):
    """One immutable observation. Retry with identical input returns the same references."""
    check_event_identity(identity, event)
    folder = Path(folder).resolve(strict=True)
    directory = location(folder, identity)
    with closing(sqlite3.connect(directory / "lock.db")) as lock, lock:
        lock.execute("BEGIN IMMEDIATE")
        return _capture(folder, directory, identity, event)


def _capture(folder, directory, identity, event):
    signature = digest(json_bytes(event))
    output = directory / "observation.json"
    if output.exists():
        previous = load_json(output)
        if previous["event_sha256"] != signature:
            raise ValueError("已有同一观察，新的时点应使用新的尝试编号")
        return previous
    at = event.get("observed_at") or now()
    if datetime.fromisoformat(at).tzinfo is None:
        raise ValueError("观察时刻应包含时区")
    source = event.get("source", "Appium MCP")
    moment = event.get("moment", "result")
    read = event.get("read") or {}
    gaps = list(event.get("gaps", []))
    artifacts = {}
    images = []
    actual = None
    for key in ("tree", "screenshot", "action_receipt", "read_receipt"):
        receipt = event.get(key)
        if receipt is None:
            if key in ("tree", "screenshot") or (key == "read_receipt" and read):
                gaps.append({"tree": "控件树缺失", "screenshot": "截图缺失", "read_receipt": "独立属性回执缺失"}[key])
            if key == "action_receipt" and event.get("action_state") in ("sent", "uncertain"):
                gaps.append("动作回执缺失")
            continue
        item_source = event.get("sources", {}).get(key, source)
        ref = archive(folder, directory, key + ".json", json_bytes(receipt), item_source, at)
        artifacts["receipt" if key == "action_receipt" else key + "_original"] = ref
        try:
            if key == "tree":
                artifacts["evidence"] = archive(folder, directory, "tree.xml", raw_tree(receipt), item_source, at)
            elif key == "screenshot":
                image = archive(folder, directory, "frame.png", screenshot_bytes(receipt), item_source, at)
                images.append(dict(image, moment=moment, role=event.get("role", "context"), relevance="relevant"))
            elif key == "read_receipt":
                call = dict(tool=PREFIX + "appium_get_element_attribute",
                            arguments=dict(attribute=read["attribute"], elementUUID=read["elementUUID"]))
                value = payload(receipt, call)
                if not isinstance(value, (str, bool)):
                    raise ValueError("独立属性缺少值")
                actual = value if isinstance(value, str) else str(value).lower()
                artifacts["read_receipt"] = ref
            elif receipt.get("isError"):
                gaps.append("动作回执报告失败")
        except (RuntimeError, ValueError, TypeError, OSError, KeyError, ET.ParseError) as exc:
            gaps.append(("截图缺失" if key == "screenshot" else key) + " · " + str(exc))
    if event.get("video"):
        video = event["video"]
        path = (folder / video["path"]).resolve(strict=True)
        if not path.is_relative_to(folder) or apk_digest(path) != video["sha256"]:
            raise ValueError("原片与本次记录不一致")
        segment = load_json(path.parent / "segment.json")
        if (segment["status"] not in ("saved", "partial")
                or any(segment["identity"][k] != identity[k] for k in ("task_id", "sessionId", "device"))
                or any(video.get(k) != segment["video"].get(k) for k in ("path", "sha256", "coverage_start_s", "coverage_end_s"))):
            raise ValueError("原片的实际覆盖区间、会话或设备不符")
        start, end, offset = (video[k] for k in ("coverage_start_s", "coverage_end_s", "offset_s"))
        if not all(isinstance(n, (float, int)) and math.isfinite(n) for n in (start, end, offset)) or not 0 <= start <= offset <= end:
            raise ValueError("关键帧超出原片覆盖区间")
        artifacts["video"] = dict(video, offset_basis="指定的原片定位点")
        if event.get("extract_frame"):
            # Choose an actual presentation timestamp, so a reader can locate the exact frame in VFR video.
            clock_file = path.parent / "frame-times.json"
            if segment.get("frame_times"):
                if apk_digest(clock_file) != segment["frame_times"]["sha256"]:
                    raise ValueError("原片解码帧时点摘要已变化")
                times = load_json(clock_file)
            else:
                times = video_info(path, {}, include_times=True, keep_prefix=True)["times"]
            index = min(range(len(times)), key=lambda i: abs(times[i] - offset * 1000))
            proc = subprocess.run([decoder({}), "-nostdin", "-v", "error", "-i", str(path), "-map", "0:v:0",
                                   "-vf", f"select=eq(n\\,{index})", "-frames:v", "1", "-f", "image2pipe",
                                   "-c:v", "png", "-"], capture_output=True, timeout=180)
            if proc.returncode:
                gaps.append("录像关键帧提取失败")
            else:
                validate_screenshot(proc.stdout)
                frame = archive(folder, directory, "keyframe.png", proc.stdout, "录像关键帧", at)
                images.append(dict(frame, role="context", relevance="relevant", moment="keyframe",
                                   video=video["path"], offset_s=times[index] / 1000, offset_basis="解码帧 PTS"))
    observation = dict(attempt_id=identity["attempt_id"], identity=identity, moment=moment, observed_at=at,
                       actual=actual, read=read, action_state=event.get("action_state", "observed"),
                       images=images, artifacts=artifacts, evidence_gaps=gaps, event_sha256=signature)
    save_json(output, observation)
    return observation


def recapture_observation(folder, original, event):
    """Consume the original gap's single read-only capture round, also after process restart."""
    folder = Path(folder).resolve(strict=True)
    identity = original["identity"]
    directory = location(folder, identity)
    if (load_json(directory / "observation.json") != original
            or any(image["moment"] != "keyframe" for image in original["images"])):
        raise ValueError("原步骤已经有图或原件身份不符")
    if any(k in event for k in ("action_receipt", "action", "read_receipt")):
        raise ValueError("补图仅允许只读观察")
    if event.get("sessionId") != identity["sessionId"] or event.get("device") != identity["device"]:
        raise ValueError("补图会话或设备与原尝试不符")
    with closing(sqlite3.connect(directory / "lock.db")) as lock, lock:
        lock.execute("BEGIN IMMEDIATE")
        result_file = directory / "supplement.json"
        if result_file.exists():
            return load_json(result_file)
        at = event.get("observed_at") or now()
        attempt = dict(identity, attempt_id="@supplement:" + digest(json_bytes(identity))[:32])
        result = dict(attempt_id=attempt["attempt_id"], observed_at=at, source_gap=identity,
                      images=[], evidence_gaps=[], artifacts={}, actual=None, action_state="observed")
        # Reserve before touching a receipt. An interrupted round must never prompt another submission.
        save_json(result_file, dict(result, evidence_gaps=["截图缺失 · 补图期间中断"]))
        try:
            if event.get("tree"):
                data = raw_tree(event["tree"])
                result["artifacts"]["evidence"] = archive(folder, directory, "supplement.xml", data, "Appium MCP", at)
            if original["action_state"] == "uncertain":
                raise ValueError("提交送达未知，仅核对现状")
            if event.get("unrecoverable_reason"):
                raise ValueError(event["unrecoverable_reason"])
            expected = original["artifacts"].get("evidence", {}).get("sha256")
            if not expected or result["artifacts"].get("evidence", {}).get("sha256") != expected:
                raise ValueError("当前页面与原步骤状态不同或无法核实")
            if digest(raw_tree(event.get("confirm_tree"))) != expected:
                raise ValueError("截图前后页面已变化")
            supplement = capture_observation(folder, attempt, dict(moment="supplement", observed_at=at,
                                             tree=event["tree"], screenshot=event.get("screenshot")))
            result.update(supplement)
            for image in result["images"]:
                image["source_gap"] = identity
            result["artifacts"]["confirm"] = archive(folder, directory, "confirm.xml",
                                                     raw_tree(event["confirm_tree"]), "Appium MCP", at)
        except (ValueError, RuntimeError, OSError, TypeError, ET.ParseError) as exc:
            result["evidence_gaps"].append("截图缺失 · " + str(exc))
        save_json(result_file, result)
        return result
