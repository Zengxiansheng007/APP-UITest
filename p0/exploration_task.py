"""Persist the cases, observations and delivery state of one module exploration."""
from contextlib import closing
import hashlib
from pathlib import Path
import re
import sqlite3
from uuid import uuid4

from . import explore_entry
from .exploration import load_json, save_json
from .publication import read_active


def task_folder(root, task_id):
    from .module_report import safe_component
    if not isinstance(task_id, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,79}", task_id):
        raise ValueError("任务编号无效")
    safe_component(task_id)
    folder = root / "tasks" / task_id
    if folder.resolve() != folder:
        raise ValueError("任务目录被重定向")
    return folder


def start(root, request):
    from .module_report import safe_component
    product = Path(request["product_dir"])
    module = safe_component(request["module"])
    if not product.is_absolute():
        raise ValueError("请核实产品绝对目录和主测模块")
    mode = request["mode"]
    device, session = request.get("device"), request.get("sessionId")
    receipt = request.get("session_receipt")
    if receipt is not None and (not device or explore_entry.dashboard_serial(receipt, session) != device):
        raise ValueError("设备与会话创建回执不符")
    if request.get("evidence_kind") == "live" and mode != "published" and session and receipt is None:
        raise ValueError("请提交真机会话的 session_receipt 或先创建任务再 bind_session")
    if mode == "published":
        handoff = read_active(root)["handoff"]
        case = handoff["case"]
        cases = [dict(case_id=handoff["review_id"], version=handoff["version"], title=case["title"],
                      preconditions=case["preconditions"], steps=[dict(step=str(i), action=row["action"],
                      expected=row["expected"]) for i, row in enumerate(case["steps"], 1)])]
    elif mode in ("reviewed", "goal"):
        cases = request["cases"]
        if mode == "reviewed" and not request.get("source"):
            raise ValueError("评审用例须指定来源")
    else:
        raise ValueError("请选择 published、reviewed 或 goal")
    if not cases or len({c["case_id"] for c in cases}) != len(cases):
        raise ValueError("需要唯一的用例或目标编号")
    clean = []
    for case in cases:
        if mode != "goal" and not case.get("version"):
            raise ValueError("缺少评审版本")
        steps = [dict(step=str(s["step"]), action=s["action"], expected=s.get("expected"),
                      assertion_kind=s.get("assertion_kind"), expected_value=s.get("expected_value"),
                      attempts=[]) for s in case["steps"]]
        if not steps or len({s["step"] for s in steps}) != len(steps):
            raise ValueError("每个步骤需要唯一编号")
        clean.append(dict(case_id=case["case_id"], title=case["title"], version=case.get("version"),
                          preconditions=case.get("preconditions", ""), steps=steps))
    task_id = request.get("task_id") or uuid4().hex
    folder = task_folder(root, task_id)
    folder.mkdir(parents=True, exist_ok=False)
    task = dict(task_id=task_id, product_dir=str(product), module=module, mode=mode, status="running",
                cases=clean, environment=dict(request.get("environment", {})), source=request.get("source", ""),
                device=device, sessionId=session, session_verified=receipt is not None,
                last_position=None, reason="")
    task["evidence_kind"] = request.get("evidence_kind", "unclassified")
    task["environment"]["证据类型"] = task["evidence_kind"]
    if receipt is not None:
        save_json(folder / "session-create.json", receipt)
    save_json(folder / "task.json", task)
    return dict(task_id=task_id, status="running", manifest=str(folder / "task.json"))


def select(rows, key, value):
    for row in rows:
        if row[key] == value:
            return row
    raise ValueError("请求的用例、步骤或尝试不属于本任务")


def record_event(folder, task, request):
    from .task_capture import capture_observation, recapture_observation
    if task["mode"] == "published":
        raise ValueError("发布版使用绑定回执的 begin/reply")
    case = select(task["cases"], "case_id", request["case_id"])
    step = select(case["steps"], "step", str(request["step"]))
    rows = step["attempts"]
    if request["action"] == "recapture_step":
        original = select(rows, "attempt_id", request["original_attempt"])
        obs = recapture_observation(folder, original, request["event"])
    else:
        if str(request["attempt_id"]).startswith("@supplement:"):
            raise ValueError("补采编号由系统分配")
        identity = dict(task_id=task["task_id"], case_id=case["case_id"], version=case.get("version"),
                        step_id=step["step"], attempt_id=request["attempt_id"], device=task["device"],
                        sessionId=task["sessionId"])
        if task.get("evidence_kind") == "live" and not task.get("session_verified"):
            raise ValueError("真机取证前须绑定已核验的会话")
        obs = capture_observation(folder, identity, request["event"])
    previous = next((r for r in rows if r["attempt_id"] == obs["attempt_id"]), None)
    if previous is not None and previous != obs:
        raise ValueError("同编号尝试已登记不同的观察")
    if previous is None:
        rows.append(obs)
        if "assessment" in case:
            case.setdefault("previous_assessments", []).append(case.pop("assessment"))
    task["last_position"] = dict(case_id=case["case_id"], step=step["step"], attempt=obs["attempt_id"])
    return dict(status="recorded", observation=obs)


def assess(folder, task, request):
    from .task_evidence import build_index
    case = select(task["cases"], "case_id", request["case_id"])
    review = request["assessment"]
    refs = review["evidence"]
    if review["status"] not in ("passed", "failed", "pending") or not str(review["reason"]).strip():
        raise ValueError("请记录本用例的复核结论和事实依据")
    for ref in refs:
        step = select(case["steps"], "step", str(ref["step"]))
        select(step["attempts"], "attempt_id", ref["attempt_id"])
    covered = {str(ref["step"]) for ref in refs}
    if review["status"] == "passed" and covered != {step["step"] for step in case["steps"]}:
        raise ValueError("用例通过须逐步关联当次现场")
    if review["status"] == "failed" and not refs:
        raise ValueError("业务不符须引用具体步骤现场")
    if review["status"] != "pending":
        evidence = build_index(dict(task, cases=[case]), folder)["cases"][0]
        supported = set()
        for ref in refs:
            step = select(evidence["steps"], "step", str(ref["step"]))
            row = select(step["attempts"], "attempt_id", ref["attempt_id"])
            if row.get("action_state") in ("uncertain", "not-sent"):
                continue
            has_frame = any(i["original"] and i["decision"] in ("keep", "duplicate") for i in row["images"])
            video = row["artifacts"].get("video", {}).get("path")
            if (step.get("assertion_kind") == "transition" and not video):
                continue
            if row.get("business_status") == "failed" and review["status"] == "passed":
                continue
            if row["business_status"] in ("passed", "failed") or has_frame or video:
                supported.add(str(ref["step"]))
        if not supported or (review["status"] == "passed" and covered != supported):
            raise ValueError("结论缺少可核对的当步原件、独立读值或转场录像")
    if case.get("assessment") != review:
        if "assessment" in case:
            case.setdefault("previous_assessments", []).append(case["assessment"])
        case["assessment"] = dict(status=review["status"], reason=review["reason"], evidence=refs)
    return dict(status="reviewed", case_id=case["case_id"])


def deliver(root, folder, task):
    from . import report_entry
    try:
        report = report_entry.run(dict(root=str(root), task_id=task["task_id"]))
        return dict(status=task["status"], html=report["html"], task_id=task["task_id"])
    except (KeyError, OSError, ValueError, RuntimeError) as exc:
        return dict(status="delivery_failed", reason=str(exc), task_id=task["task_id"],
                    manifest=str(folder / "task.json"), rebuild=dict(entry="app-report", root=str(root),
                    task_id=task["task_id"]))


def run(request):
    root = Path(request["root"]).resolve()
    action = request["action"]
    if action == "start_task":
        return start(root, request)
    folder = task_folder(root, request["task_id"])
    if not (folder / "task.json").is_file():
        raise ValueError("未找到该探索任务，请先 start_task")
    with closing(sqlite3.connect(folder / "task.lock")) as lock, lock:
        lock.execute("BEGIN IMMEDIATE")
        path = folder / "task.json"
        task = load_json(path)
        if task["status"] == "closing" and action != "interrupt_task" and (
                action != "recording" or request.get("event", {}).get("action") != "stop"):
            return dict(status="closing", reason="请取回本次已启动的录屏", task_id=task["task_id"],
                        segments=[k for k,v in task["recordings"].items() if v["status"] == "recording"])
        if task["status"] not in ("running", "closing"):
            if action in ("finish_task", "interrupt_task"):
                return deliver(root, folder, task)
            raise ValueError("本次任务已收尾")
        if action in ("bind_session", "resume_session"):
            session = request["sessionId"]
            started = task.get("recordings") or task.get("legacy_attempts") or task.get("last_position")
            if not session or explore_entry.dashboard_serial(request["session_receipt"], session) != task["device"]:
                raise ValueError("会话创建回执与指定设备不符")
            if action == "resume_session":
                if (task["mode"] == "published" or request.get("previous_sessionId") != task["sessionId"]
                        or session == task["sessionId"] or not task.get("session_verified")
                        or any(s["status"] == "recording" for s in task.get("recordings", {}).values())):
                    raise ValueError("仅可在旧录屏已收尾后从同一设备的新会话继续")
                task.setdefault("previous_sessions", []).append(task["sessionId"])
            elif started and task["sessionId"] != session:
                raise ValueError("取证后请显式核对旧会话并使用 resume_session")
            task["sessionId"] = session
            task["session_verified"] = True
            task["evidence_kind"] = "live"
            task["environment"]["证据类型"] = "live"
            receipts = folder / "sessions"
            receipts.mkdir(exist_ok=True)
            name = hashlib.sha256(session.encode()).hexdigest() + ".json"
            save_json(receipts / name, request["session_receipt"])
            if request.get("package"):
                task["environment"]["package"] = request["package"]
            result = dict(status="bound", sessionId=session)
        elif action == "recording":
            from .task_capture import recording_segment
            identity = dict(task_id=task["task_id"], case_id="task", step_id="recording",
                            attempt_id=request["segment_id"], device=task["device"], sessionId=task["sessionId"])
            segment = recording_segment(folder, identity, request["event"])
            task.setdefault("recordings", {})[request["segment_id"]] = segment
            result = dict(status=segment["status"], segment=segment)
        elif action == "assess_case":
            result = assess(folder, task, request)
        elif action in ("capture_step", "recapture_step"):
            result = record_event(folder, task, request)
        elif action in ("finish_task", "interrupt_task"):
            if action == "interrupt_task" and not request.get("reason"):
                raise ValueError("请说明中断原因")
            task.update(status="interrupted" if action == "interrupt_task" else "completed",
                        reason=request.get("reason", ""))
            result = {}
        elif task["mode"] == "published":
            case = task["cases"][0]
            if action == "begin":
                if task["sessionId"] and task["sessionId"] != request.get("sessionId"):
                    raise ValueError("正式探索会话与任务不符")
                task["sessionId"] = request.get("sessionId")
                from .device import load_pilot
                serial = load_pilot(root)["serial"]
                if task["device"] and task["device"] != serial:
                    raise ValueError("正式探索设备与已发布试点不符")
                task["device"] = serial
                task["evidence_kind"] = request["evidence_kind"]
                task["environment"]["证据类型"] = request["evidence_kind"]
            if (request.get("review_id"), request.get("version")) != (case["case_id"], case["version"]):
                raise ValueError("用例或版本不属于本次任务")
            if action != "begin" and request.get("attempt") not in [a["attempt"] for a in task.get("legacy_attempts", [])]:
                raise ValueError("尝试不属于本次任务")
            result = explore_entry.run_attempt(request)
            original = result.get("attempt") if action == "begin" else request.get("attempt")
            if original:
                ref = dict(kind="exploration", attempt=original, review_id=case["case_id"], version=case["version"])
                if ref not in task.setdefault("legacy_attempts", []):
                    task["legacy_attempts"].append(ref)
                task["last_position"] = dict(case_id=case["case_id"], step=result.get("step", request.get("step")), attempt=original)
            if not result.get("next") and result.get("status") in ("passed", "failed", "blocked"):
                task.update(status=result["status"], reason=result.get("result", {}).get("reason") or
                            "、".join(result.get("differences", [])))
        else:
            raise ValueError("请选择 capture_step、recapture_step、finish_task 或 interrupt_task")
        active = [k for k,v in task.get("recordings", {}).items() if v["status"] == "recording"]
        if task["status"] == "interrupted":
            for key in active:
                task["recordings"][key].update(status="gap", reason="中断收尾时未能取回原片：" + task["reason"])
            active = []
        if task["status"] not in ("running", "closing") and active:
            task["terminal_status"] = task["status"]
            task["status"] = "closing"
        if task["status"] == "closing":
            if active:
                save_json(path, task)
                return dict(status="closing", task_id=task["task_id"], segments=active,
                            reason="请取回本次已启动的录屏，再交付报告")
            task["status"] = task.pop("terminal_status")
        save_json(path, task)
        if task["status"] != "running":
            delivery = deliver(root, folder, task)
            return dict(result, delivery=delivery, html=delivery.get("html"), status=delivery["status"])
        return result
