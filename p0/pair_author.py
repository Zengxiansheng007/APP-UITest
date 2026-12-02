"""Turn a checked native recording into source-linked Chinese candidate cases."""
import hashlib
import json
from pathlib import Path
import subprocess
from bisect import bisect_left
from tempfile import TemporaryDirectory

from .gestures import gestures
from .alignment import public_input_value
from .computer import save_candidate
from .publication import publication_lock
from .record_entry import decoder
from .review import questions


VERBS = {"tap": "点按", "long_press": "长按", "swipe": "滑动", "multi_touch": "多指操作待核", "unknown": "落点及手势待核"}
DIRECTIONS = {"up": "向上", "down": "向下", "left": "向左", "right": "向右", "return": "往返"}


def functional_view(item):
    """Project complete same-field key sequences while retaining the raw candidate."""
    raw, case = item["steps"], item["case"]
    entries = case["steps"]
    checks = {c["event_id"]: c for c in item["alignment"]["checks"] if c["passed"]}
    data = dict(case["data"])
    public_value = public_input_value(data.get("试点数据", ""))
    steps, business = [], []
    i = 0
    while i < len(raw):
        end, value, field = i, "", None
        evidence = []
        for n in range(i, len(raw)):
            step = raw[n]
            if step["gap"] or len(step["event_ids"]) != 1:
                break
            check = checks.get(step["event_ids"][0], {})
            typed = check.get("typed_input")
            if typed:
                if (typed["before_text"] != value or (field is not None and typed["field"] != field)
                        or typed["before_text"] + step["input"] != typed["after_text"]):
                    break
                field, value = typed["field"], typed["after_text"]
                evidence.extend(step["input_evidence"])
                if value == public_value:
                    end = n
                    break
            elif (check.get("control") not in {"shift", "numeric-layout", "keyboard-layout"}
                    or not step["action"].startswith("点按 ")):
                break
            if step["expected"] or step["expected_sources"]:
                break  # A separate reviewed business rule must remain visible.
        if end == i:
            steps.append(dict(raw[i]))
            business.append(dict(entries[i]))
        else:
            span = raw[i:end+1]
            ids = [s["event_ids"][0] for s in span]
            source = "；".join(s["source"] for s in span)
            action = f"在{field}输入框输入 {value}"
            name = "试点数据" if value == data["试点数据"] else f"步骤{i+1}完整输入"
            data[name] = value
            details = dict(raw[end], action=action, input=value, event_ids=ids, input_evidence=evidence,
                           source=source, video_interval_ms=[raw[i]["video_interval_ms"][0], raw[end]["video_interval_ms"][1]])
            if any("traces" in s for s in span):
                details["traces"] = list(dict.fromkeys(trace for s in span for trace in s["traces"]))
            steps.append(details)
            business.append(dict(entries[end], action=action, source=source, data_refs=[name]))
        i = end + 1
    refs = {"试点数据"} | {ref for entry in business for ref in entry["data_refs"]}
    return dict(case, steps=business, data={k:v for k,v in data.items() if k in refs}), steps


def candidate(pair, video, touch, actions, goal, rule_ref, checks, frames):
    pilot = pair["pilot"]
    data = {"试点数据": pilot["data"]} if pilot.get("data") else {}
    steps, case_steps, missing = [], [], []
    for i, item in enumerate(actions, 1):
        ids = item["event_ids"]
        start, end = item["video_interval_ms"]
        source = f"{touch.name}#{','.join(ids)} / {video.name} @ {start}–{end} ms"
        target = item.get("target")
        action = DIRECTIONS.get(item["direction"], "") + VERBS[item["kind"]] + " " + (target or "对象待核")
        typed = checks.get(ids[0], {}).get("typed_input")
        input_value = ""
        input_origin = {}
        refs = ["试点数据"] if data and data["试点数据"] in (target or "") else []
        if typed:
            if len(ids) != 1 or item["kind"] != "tap" or item["status"] != "identified":
                raise ValueError("键入原帧与已辨认的单指按键不符")
            input_value = checks[ids[0]]["label"]
            action = f"在{typed['field']}输入框键入 {input_value}"
            indices = [typed["before_frame"], checks[ids[0]]["frame"], typed["after_frame"]]
            name = "试点数据" if input_value == data["试点数据"] else f"步骤{i}输入"
            data[name] = input_value
            refs = [name]
            input_origin = dict(input_after=typed["after_text"], input_evidence=[frames[index] for index in indices])
        gap = item["status"] != "identified" or not target
        if gap:
            missing.append(f"{','.join(ids)} 操作对象或手势缺证，请核对原帧，仍不可辨时补录")
        expected = (goal.get("success") or "") if i == len(actions) else ""
        claims = [dict(source=f"{touch.name}#{rule_ref}", expected=expected)] if expected else []
        common = dict(action=action, expected=expected, source=source, expected_sources=claims)
        steps.append(dict(**common, input=input_value, **input_origin, event_ids=ids, video_interval_ms=[start,end],
                          gap=gap, observation=item["observation"]))
        case_steps.append(dict(**common, data_refs=refs))
    case = dict(title=goal.get("goal"), role=pilot.get("role"), preconditions=pilot.get("start_state"),
                data=data, steps=case_steps, source=str(touch))
    if not data:
        missing.append("请澄清本次专用测试数据")
    return dict(mode="finger", evidence_kind=pair["evidence_kind"], recording_id=pair["recording_id"],
                video=str(video), touch=str(touch), video_sha256=pair["video"]["sha256"],
                touch_sha256=hashlib.sha256(touch.read_bytes()).hexdigest(), pilot_sha256=pair["pilot_sha256"],
                case=case, steps=steps, questions=missing + questions(case))


def inspect_frames(request, result, dest):
    times = result["frame_times_ms"]
    selected = {}
    for check in result["checks"]:
        if typed := check.get("typed_input"):
            for index in (typed["before_frame"], check["frame"], typed["after_frame"]):
                selected.setdefault(index, set()).add(check["event_id"])
    if result.get("clock_method") == "unmapped":
        indices = request.get("inspection_indices", [i*(len(times)-1)//16 for i in range(17)])
        if not isinstance(indices, list) or not indices or any(type(i) != int or not 0 <= i < len(times) for i in indices):
            raise ValueError("查看原帧的 inspection_indices 需为有效帧号列表")
        selected.update((i, set()) for i in indices)
    for contact in result["contacts"]:
        if "video_interval_ms" not in contact:
            continue
        start, end = contact["video_interval_ms"]
        for stamp in (start - 80, start, end, end + 120):
            idx = min(bisect_left(times, stamp), len(times)-1)
            selected.setdefault(idx, set()).add(contact["event_id"])
    frames = []
    directory = dest / "inspection"
    directory.mkdir(exist_ok=True)
    # Chunk long sessions to keep Windows command lines bounded.
    indices = sorted(selected)
    for i in range(0, len(indices), 128):
        chunk = indices[i:i+128]
        expression = "+".join(f"eq(n,{n})" for n in chunk)
        with TemporaryDirectory(dir=directory) as tmp:
            command = [decoder(request), "-nostdin", "-loglevel", "error", "-i", str(request["video"]),
                       "-map", "0:v:0", "-vf", f"select='{expression}'", "-vsync", "0",
                       str(Path(tmp) / "%05d.png")]
            proc = subprocess.run(command, capture_output=True, timeout=180)
            if proc.returncode:
                raise ValueError("无法从原视频派生带时标检查帧")
            for ordinal, index in enumerate(chunk, 1):
                target = directory / f"frame-{index}-{times[index]}ms.png"
                decoded = Path(tmp) / f"{ordinal:05d}.png"
                if target.exists():
                    if target.read_bytes() != decoded.read_bytes():
                        raise ValueError("既有检查帧与本次解码不符，请核对原视频和解码器")
                else:
                    decoded.replace(target)
                frames.append(dict(frame=index, video_ms=times[index], file=str(target),
                                   event_ids=sorted(selected[index])))
    return frames


def split_goals(pilot, actions, segments):
    specifications = segments or pilot.get("goals")
    if not specifications:
        return [(pilot, actions, "pilot.success")]
    groups = []
    remaining = actions
    for i, goal in enumerate(specifications):
        if not isinstance(goal.get("goal"), str) or not goal["goal"].strip():
            raise ValueError("请标明根据原帧辨认出的业务目标")
        if segments:
            ends = [n for n, a in enumerate(remaining) if goal.get("through_event") in a["event_ids"]]
            # An inferred segment cannot establish a new business expectation.
            goal = {**goal, "success": pilot.get("success") if goal["goal"] == pilot.get("goal") else None}
            rule_ref = "pilot.success"
        else:
            ends = [n for n, a in enumerate(remaining) if a["control"] == goal["through_control"]]
            rule_ref = f"pilot.goals[{i}].success"
        if len(ends) != 1:
            raise ValueError("各目标的终点控件有歧义或缺证，请集中澄清目标边界")
        end = ends[0] + 1
        previous = goal.get("previous_output")
        if previous and (not groups or groups[-1][0].get("output") != previous):
            raise ValueError("后一目标的前置数据与上一目标产出不一致，请澄清")
        groups.append((goal, remaining[:end], rule_ref))
        remaining = remaining[end:]
    if remaining:
        raise ValueError("尚有手势未关联业务目标，请集中澄清")
    return groups


def transcribe(request):
    if not all(request.get(k) for k in ("video", "touch")):
        raise ValueError("请提供 APP-UITest 同次视频和触点原件，缺件请补录；独立 Inspector 代码不可转写")
    video, touch = (Path(request[k]).resolve() for k in ("video", "touch"))
    if not video.is_file() or not touch.is_file():
        raise ValueError("无法找到本次视频或触点原件，请恢复对应文件，缺失时补录")
    pair = json.loads(touch.read_text("utf-8"))
    if pair.get("state") != "complete":
        raise ValueError("本次录制未完整收尾，请保留原件并补录")
    result = gestures(dict(request, include_frame_times=True), inspect_unmapped=True)
    dest = (Path(request["root"]).resolve() / "recordings" / video.stem) if request.get("root") else touch.parent
    dest.mkdir(parents=True, exist_ok=True)
    actions = result["gestures"]
    checks = {c["event_id"]: c for c in result["checks"] if c["passed"]}
    frames = {}
    if any(c.get("typed_input") for c in checks.values()):
        for frame in inspect_frames(request, result, dest):
            file = Path(frame["file"])
            frames[frame["frame"]] = dict(frame=frame["frame"], video_ms=frame["video_ms"],
                                          file=file.relative_to(dest).as_posix(),
                                          sha256=hashlib.sha256(file.read_bytes()).hexdigest())
    for action in actions:
        # Record what was visible at contact when no later screen reaction has been observed.
        if action["observation"] is None and action["status"] == "identified":
            check = checks[action["event_ids"][0]]
            action["observation"] = dict(frame=check["frame"], video_ms=check["observed_ms"],
                                         text=f"手点落在 {check['label']} 控件内", phase="contact")
    if not actions:
        return dict(candidates=[], candidate_paths=[], inspection_frames=inspect_frames(request, result, dest),
                    review_task=dict(source="同次原生视频", video_size=result["video_size"],
                                     clock_method=result["clock_method"], verified=False,
                                     clock_reason=result.get("clock_reason"), frame_count=len(result["frame_times_ms"]),
                                     anchor_events=[result["contacts"][n]["event_id"] for n in (0, -1)]
                                     if len(result["contacts"]) >= 2 else [],
                                     instruction="可用 inspection_indices 指定原帧号查看。请确认首尾手点无业务副作用并记录前后画面，独立定位中段控件。"
                                                 "可见键入须核对输入框前后值、键名和绑定的公开数据，"
                                                 "将 anchors 和 observations 附回同一入口。"),
                    questions=["中段手点与控件尚未核实，请先检查原帧，关键动作缺证时补录"])
    groups = split_goals(pair["pilot"], actions, request.get("segments"))
    items, paths = [], []
    for n, (goal, group, rule_ref) in enumerate(groups, 1):
        item = candidate(pair, video, touch, group, goal, rule_ref, checks, frames)
        item["alignment"] = dict(verified=result["verified"], method=result["observation_method"],
                                 checks=[checks[event] for action in group for event in action["event_ids"]
                                         if event in checks])
        if request.get("anchors"):
            item["alignment_anchors"] = request["anchors"]  # Replay the same frame-to-device clock mapping at handoff.
        target = dest / ("candidate.json" if len(groups) == 1 else f"candidate-{n:02d}.json")
        if goal.get("previous_output"):
            start = item["case"]["preconditions"] or "起点待澄清"
            item["case"]["preconditions"] = f"{start}；使用 {Path(paths[-1]).name}#output 的{goal['previous_output']}"
        if goal.get("output"):
            item["output"] = goal["output"]
        if any(step["input"] for step in item["steps"]):
            item["functional_case"], _ = functional_view(item)
            raw_questions = questions(item["case"])
            item["functional_questions"] = ([q for q in item["questions"] if q not in raw_questions]
                                            + questions(item["functional_case"]))
        with publication_lock(dest):
            target = save_candidate(target, item)
        items.append(item)
        paths.append(str(target))
    response = dict(candidates=items, candidate_paths=paths, questions=[q for item in items for q in item["questions"]])
    if request.get("inspect_frames") or any(step["gap"] for item in items for step in item["steps"]):
        response["inspection_frames"] = inspect_frames(request, result, dest)
    return response
