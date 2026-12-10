"""Drive an Appium MCP exploration one correlated call and receipt at a time."""
import base64
from datetime import datetime, timezone
import json
import hashlib
from pathlib import Path
import re
import sqlite3
import secrets
import tempfile
import time
from uuid import uuid4
import xml.etree.ElementTree as ET

from . import device, prepare_entry, step_originals, verify_entry
from .explore import ObservationGap, locate, validate
from .exploration import load_json, save_json
from .explore_model import ask_provider
from .publication import read_active

PREFIX = "mcp__appium_mcp__"
W3C_ID = "element-6066-11e4-a52e-4f735466cecf"


def payload(receipt, call):
    if not isinstance(receipt, dict) or receipt.get("isError"):
        raise ObservationGap("Appium MCP 调用失败，请检查会话、权限及连接")
    value = receipt.get("structuredContent")
    if value is None:
        pieces = [item["text"] for item in receipt.get("content", []) if item.get("type") == "text"]
        if not pieces:
            raise ObservationGap("工具未返回文本或结构化读数")
        value = "\n".join(pieces)
        if call["tool"] == PREFIX + "appium_get_page_source" and value.startswith("Page source retrieved successfully:"):
            wrapped = re.fullmatch(r"Page source retrieved successfully:\s*```xml\s+(<.*>)\s*```\s*", value, re.S)
            if not wrapped:
                raise ObservationGap("Appium 控件树成功回执格式无效")
            return wrapped[1]
        if call["tool"] == PREFIX + "appium_get_element_attribute" and value.startswith("elementId '"):
            uid = re.escape(call["arguments"]["elementUUID"])
            attr = re.escape(call["arguments"]["attribute"])
            match = re.fullmatch(rf"""elementId '{uid}'\r?\nAttribute "{attr}" of element {uid}: (.*)""", value, re.S)
            if not match:
                raise ObservationGap("独立属性回执与当前元素或属性不符")
            return match[1]
        if call["tool"] == PREFIX + "appium_get_element_attribute":
            return value  # A UI string can itself contain valid JSON.
        if value.lstrip().startswith(("{", "[")):
            try:
                value = json.loads(value)
            except ValueError:
                pass  # The independent reading can itself start with punctuation.
    if isinstance(value, dict) and "value" in value:
        value = value["value"]
    return value


def issue(trace, phase, tool, **arguments):
    trace["phase"] = phase
    trace["next"] = dict(tool=PREFIX + tool, arguments=dict(sessionId=trace["session"], **arguments),
                         token=uuid4().hex)


def source(trace, phase):
    issue(trace, phase, "appium_get_page_source", saveToFile=False)


def lookup(trace, phase, selector):
    if len(selector) == 1 and "resource-id" in selector:
        strategy, query = "id", selector["resource-id"]
    elif len(selector) == 1 and "content-desc" in selector:
        strategy, query = "accessibility id", selector["content-desc"]
    else:
        def literal(value):
            return "concat(" + ",\"'\",".join("'" + part + "'" for part in value.split("'")) + ", '')"
        strategy = "xpath"
        fields = {**selector, "package": trace["pilot"]["package"]}
        query = "//*[" + " and ".join(f"@{key}={literal(value)}" for key, value in fields.items()) + "]"
    issue(trace, phase, "appium_find_elements", strategy=strategy, selector=query)


def active_step(trace):
    return trace["steps"][-1]


def start_step(trace):
    index = len(trace["steps"])
    plan = trace["plans"][index]
    reviewed = trace["review"]["case"]["steps"][index]
    result = dict(status="pending", expected=plan["expected"], actual=None, object=None,
                  action_state="not-sent", before=None, evidence=None, reason="")
    trace["steps"].append(dict(index=index+1, plan=plan, reviewed=reviewed, result=result))
    if index == 0:
        issue(trace, "identity", "appium_mobile_device_info", action="info")
    else:
        source(trace, "before")


def published_expected(release, step):
    assertion, = step["postconditions"]
    kind, _, key = assertion["expected_ref"].partition(":")
    if (assertion["operator"], kind) == ("equals", "parameter"):
        binding, = (b for b in release["source"]["parameter_bindings"] if b["parameter_id"] == key)
        return release["data"]["parameters"][binding["label"]]
    if (assertion["operator"], kind, key) == ("equals", "test-data", "/expected_defaults/" + step["step_id"]):
        return release["data"]["expected_defaults"][step["step_id"]]
    if (assertion["operator"], kind, key) == ("visible", "state", step["step_id"]):
        state = release["data"]["expected_defaults"][key]
        # The order detail templates also support taps with no input parameter.
        return state.removeprefix("详情显示 ")
    raise ValueError("已发布断言缺少可解析的读值，请回双评审")


def matches_publication(release, step, plan):
    attribute = step.get("binding_ref")
    return ((attribute is None or attribute == "android-attribute:" + plan["attribute"])
            and plan["expected"] == published_expected(release, step)
            and (attribute is not None or bool(plan["expected"])))


def begin(request, root, release):
    packet = release["handoff"]
    kind = request["evidence_kind"]
    pilot = device.load_pilot(root)
    if pilot.get("evidence_kind", "live") != kind:
        raise ValueError("起点核对必须使用已绑定的证据类型")
    preparation = None
    if kind != "live":
        preparation = prepare_entry.check({**request, "action": "recheck"})
        if preparation["status"] != "ready":
            return dict(status="blocked", route="app-prepare", differences=preparation["differences"])
    case = packet["case"]
    plans = request["plans"]
    if len(plans) != len(case["steps"]) or not plans:
        raise ValueError("请按定稿提供逐步计划")
    for reviewed, published, plan in zip(case["steps"], release["source"]["steps"], plans):
        validate(plan)
        data = [case["data"][key] for key in reviewed["data_refs"]]
        if not matches_publication(release, published, plan):
            raise ValueError("读值属性或预期与定稿不符，请补充有来源的读值绑定并返回双评审（规则与全文）")
        if plan["action"] == "input" and plan.get("value") not in data:
            raise ValueError("输入与已评审数据不符")
    session = request.get("sessionId")
    if not isinstance(session, str) or not session.strip():
        return dict(status="blocked", route="app-prepare", differences=["需先在绑定设备建立 Appium 会话"])
    folder = root / "explorations" / uuid4().hex
    folder.mkdir(parents=True)
    trace = dict(status="running", formal=True, evidence_kind=kind,
                 session=session, pilot=pilot, start=None,
                 plans=plans, steps=[], calls=[], model_enabled=False,
                 manifest_sha256=packet["publication"]["manifest_sha256"],
                 review=dict(id=packet["review_id"], version=packet["version"], state="final", case=case))
    if request.get("task_id"):
        trace["task_id"] = request["task_id"]
    if preparation:
        trace["start"] = prepare_entry.capture_start(preparation["observation"], folder)
    else:
        trace["start_context"] = request.get("context", {})
        trace["dashboard_serial"] = dashboard_serial(request.get("session_receipt"), session)
    start_step(trace)
    return persist(folder, trace)


def dashboard_serial(receipt, session):
    if not isinstance(receipt, dict) or receipt.get("isError"):
        return None
    content = receipt.get("content", [])
    creation = "ANDROID session created successfully with ID: " + session
    if not any(item.get("type") == "text" and item.get("text", "").splitlines()[:1] == [creation]
               for item in content):
        return None
    resources = [item["resource"] for item in content if item.get("type") == "resource"
                 and item.get("resource", {}).get("uri") == "ui://appium-mcp/session-dashboard/" + session
                 and item["resource"].get("mimeType") == "text/html"]
    if len(resources) != 1:
        return None
    fields = re.findall(r"<label>UDID</label>\s*(<value>.*?</value>)", resources[0].get("text", ""), re.S)
    if len(fields) != 1:
        return None
    try:
        field = ET.fromstring(fields[0])
    except ET.ParseError:
        return None
    if len(field) != 1 or field[0].tag != "code":
        return None
    return "".join(field[0].itertext()).strip() or None


def persist(folder, trace):
    report = folder / "report.json"
    save_json(report, trace)
    result = active_step(trace)["result"]
    return dict(attempt=folder.name, report=str(report), status=trace["status"], next=trace.get("next"),
                step=active_step(trace)["index"], result=result, verification=trace.get("verification"),
                route=trace.get("route"), proposal=trace.get("proposal"))


def remove_identity_file(folder, trace):
    path = f"/data/local/tmp/p0-identity-{folder.name}.bin"
    device.adb("-s", trace["pilot"]["serial"], "shell", "rm", "-f", path)
    trace["identity_check"]["cleanup"] = "removed"


def begin_identity_pull(folder, trace):
    challenge = secrets.token_bytes(32)
    path = f"/data/local/tmp/p0-identity-{folder.name}.bin"
    trace["identity_check"].update(method="adb-push-appium-pull", sha256=hashlib.sha256(challenge).hexdigest(),
                                   remote_path=path, cleanup="pending")
    issue(trace, "identity_pull", "appium_mobile_file", action="pull", remotePath=path)
    persist(folder, trace)  # Make an interrupted transfer recoverable by its attempt ID.
    with tempfile.TemporaryDirectory(dir=folder) as temp:
        local = Path(temp) / "challenge.bin"
        local.write_bytes(challenge)
        try:
            device.adb("-s", trace["pilot"]["serial"], "push", str(local), path)
        except (RuntimeError, OSError):
            remove_identity_file(folder, trace)
            raise


def verify_identity_pull(trace, value):
    check = trace["identity_check"]
    if not isinstance(value, dict) or value.get("remotePath") != check["remote_path"]:
        raise ObservationGap("Appium 文件读回路径与本次核对不符")
    platform = value.get("platform")
    if not isinstance(platform, str) or platform.casefold() != "android":
        raise ObservationGap("Appium 文件读回回执缺少有效的 Android 平台标识")
    encoded = value.get("contentBase64")
    if not isinstance(encoded, str) or len(encoded) != 44:
        raise ObservationGap("缺少本次会话设备核对文件内容")
    actual_sha = hashlib.sha256(base64.b64decode(encoded, validate=True)).hexdigest()
    if actual_sha != check["sha256"]:
        raise ObservationGap("Appium 读回与目标 ADB 设备的核对文件不一致")
    check["observed_sha256"] = actual_sha


def advance(folder, trace, value):
    phase = trace["phase"]
    step = active_step(trace)
    plan, result = step["plan"], step["result"]
    if phase == "identity":
        identity = value if isinstance(value, dict) else {}
        identifiers = [identity[key] for key in ("udid", "serial", "serialNumber", "realDeviceSerial")
                       if isinstance(identity.get(key), str) and identity[key]]
        serial = trace["pilot"]["serial"]
        dashboard = trace.get("dashboard_serial")
        trace["identity_check"] = dict(sessionId=trace["session"], expected_serial=serial, observed_serials=identifiers)
        if (dashboard and dashboard != serial) or any(identifier != serial for identifier in identifiers):
            raise ObservationGap("Appium 会话未返回与试点设备一致的序列号")
        if not identifiers:
            if trace["evidence_kind"] != "live" or not dashboard or not identity.get("androidId"):
                raise ObservationGap("Appium 会话未提供与试点设备一致的身份依据")
            begin_identity_pull(folder, trace)
            return
        trace["session_device"] = dict(sessionId=trace["session"], serial=serial)
        source(trace, "start" if trace["start"] is None else "before")
    elif phase == "identity_pull":
        verify_identity_pull(trace, value)
        trace["session_device"] = dict(sessionId=trace["session"], serial=trace["pilot"]["serial"])
        source(trace, "start")
    elif phase in ("start", "before", "after"):
        raw = value.get("source") if isinstance(value, dict) else value
        if not isinstance(raw, str):
            raise ObservationGap("缺少当次原始控件树")
        if phase == "start":
            (folder / "start.xml").write_bytes(raw.encode("utf-8"))
            checked = prepare_entry.check(dict(action="recheck", root=str(folder.parent.parent),
                                               evidence_kind="live", context=trace["start_context"]), page_source=raw)
            trace["start"] = prepare_entry.capture_start(checked["observation"], folder)
            trace["start"]["source"] = "start.xml"
            trace["start"]["source_provider"] = "Appium MCP"
            trace["start"]["screenshot_provider"] = "ADB"
            trace["start"]["source_sha256"] = hashlib.sha256(raw.encode("utf-8")).hexdigest()
            if checked["status"] != "ready":
                raise ObservationGap("；".join(checked["differences"]))
            phase = trace["phase"] = "before"
        name = f"{step['index']}-{phase}-{uuid4().hex}.xml"
        original = raw.encode("utf-8")
        (folder / name).write_bytes(original)
        before = phase == "before"
        field = "before" if before else "evidence"
        result[field] = name
        result["artifact_sha256"] = {**result.get("artifact_sha256", {}),
                                     field: hashlib.sha256(original).hexdigest()}
        if trace.get("task_id"):
            issue(trace, "frame_" + field, "appium_screenshot", returnRawBase64=False)
        else:
            locate_step(trace, raw, before)
    elif phase in ("target", "reader"):
        if isinstance(value, dict):
            value = value.get("elements")
        if not isinstance(value, list) or len(value) != 1 or not isinstance(value[0], dict):
            raise ObservationGap("定位结果不唯一，请重新观察")
        uid = next((value[0][key] for key in (W3C_ID, "elementUUID", "elementId", "ELEMENT") if value[0].get(key)), None)
        if not isinstance(uid, str) or not uid:
            raise ObservationGap("Appium 未返回可用的元素 ID")
        if phase == "reader":
            issue(trace, "value", "appium_get_element_attribute", elementUUID=uid, attribute=plan["attribute"])
        elif plan["action"] == "observe":
            result["action_state"] = "observed"
            trace["deadline"] = time.time() + plan["timeout_s"]
            source(trace, "after")
        else:
            result["action_state"] = "uncertain"  # Persist before returning any side-effecting call.
            if plan["action"] == "tap":
                issue(trace, "action", "appium_gesture", action="tap", elementUUID=uid)
            else:
                issue(trace, "action", "appium_set_value", elementUUID=uid, text=plan["value"])
    elif phase == "action":
        result["action_state"] = "sent"
        result["action_receipt"] = value
        trace["deadline"] = time.time() + plan["timeout_s"]
        source(trace, "after")
    elif phase == "value":
        actual = value if isinstance(value, str) else str(value).lower() if type(value) is bool else None
        if actual is None or actual != result["read_object"][plan["attribute"]]:
            raise ObservationGap("独立读值与同次控件树不一致，请重新观察")
        result["actual"] = actual
        if actual != plan["expected"] and time.time() < trace["deadline"]:
            step.setdefault("attempts", []).append(dict(plan=plan, result=dict(result)))
            source(trace, "after")
            return
        trace.update(phase="verify", status="pending", route="recheck")
        save_json(folder / "report.json", trace)
        verify_receipt(folder, trace)


def store_step_frame(folder, trace, field, receipt, *, confirmed=False):
    step = active_step(trace)
    result = step["result"]
    if not confirmed:
        step_originals.capture_original(folder, step, field, receipt)
    image_key = step_originals.IMAGE_FIELDS[field]
    if trace.get("task_id") and not result[image_key]:
        # The same page is still active. Never reissue a business action for a missing frame.
        gaps = result.setdefault("recapture_rounds", {})
        tree_id = result["artifact_sha256"][field]
        gap = gaps.get(image_key)
        if not gap or gap["tree_sha256"] != tree_id:
            gaps[image_key] = dict(tree_sha256=tree_id, observed_at=datetime.now(timezone.utc).isoformat(),
                                   reason=result["image_gaps"][image_key])
            source(trace, "recapture_" + field)
            return
    gap = result.get("recapture_rounds", {}).get(image_key, {})
    if (not confirmed and result[image_key] and gap.get("capture_issued")
            and gap["tree_sha256"] == result["artifact_sha256"][field]):
        gap.update(candidate=result[image_key], sha256=result["artifact_sha256"].pop(image_key),
                   captured_at=datetime.now(timezone.utc).isoformat())
        result[image_key] = None
        result.setdefault("image_gaps", {})[image_key] = "截图缺失 · 补图已取，尚待控件树核实"
        source(trace, "confirm_recapture_" + field)
        return
    before = field == "before"
    raw = (folder / result[field]).read_bytes()
    if hashlib.sha256(raw).hexdigest() != result["artifact_sha256"][field]:
        raise ObservationGap("当次控件树在截图期间已变更")
    locate_step(trace, raw, before)


def locate_step(trace, raw, before):
    step = active_step(trace)
    result, plan = step["result"], step["plan"]
    selector = plan["target" if before else "read"]
    obj = locate(raw, selector, trace["pilot"]["package"])
    if not before and (plan["attribute"] not in obj or obj.get("password") == "true"):
        raise ObservationGap("缺少可独立核验的属性")
    result["object" if before else "read_object"] = obj
    lookup(trace, "target" if before else "reader", selector)


def verify_receipt(folder, trace):
    step = active_step(trace)
    plan, result = step["plan"], step["result"]
    request = dict(root=str(folder.parent.parent), attempt=folder.name, kind="exploration",
                   review_id=trace["review"]["id"], version=trace["review"]["version"], step=step["index"])
    try:
        verdict = verify_entry.run(request)
    except (OSError, RuntimeError, ValueError) as exc:
        result.update(status="pending", reason=str(exc))
        return
    trace["verification"] = verdict
    status = plan["on_timeout"] if verdict["status"] == "failed" else verdict["status"]
    result.update(status=status, reason=verdict["reason"])
    if status != "passed" and result.get("evidence"):
        result["moment"] = "timeout" if time.time() >= trace["deadline"] else "failure"
    trace.update(phase="verified", status=status, route=None if status == "passed" else "observe")
    if status == "passed" and len(trace["steps"]) < len(trace["plans"]):
        trace["status"] = "running"
        start_step(trace)


def run(request: dict) -> dict:
    if request.get("task_id") or request.get("action") == "start_task":
        from . import exploration_task
        return exploration_task.run(request)
    return run_attempt(request)


def run_attempt(request: dict) -> dict:
    root = Path(request["root"]).resolve(strict=True)
    release = read_active(root)
    packet = release["handoff"]
    if (request["review_id"], request["version"]) != (packet["review_id"], packet["version"]):
        raise ValueError("指定版本与发布清单不符，请回双评审与交接")
    if request["action"] in ("recapture", "recapture_reply"):
        from .gap_recapture import run as recapture
        return recapture(request, root, packet, issue, payload)
    if request["action"] == "begin":
        return begin(request, root, release)
    attempt = request["attempt"]
    if not isinstance(attempt, str) or not re.fullmatch("[a-f0-9]{32}", attempt):
        raise ValueError("探索尝试编号无效")
    folder = root / "explorations" / attempt
    if folder.resolve() != folder or not (folder / "report.json").is_file():
        raise ValueError("缺少该次探索")
    lock = sqlite3.connect(folder / "coordination.sqlite3")
    try:
        with lock:
            lock.execute("BEGIN IMMEDIATE")
            trace = load_json(folder / "report.json")
            if trace["manifest_sha256"] != packet["publication"]["manifest_sha256"]:
                raise ValueError("探索期间定稿变化，请回双评审")
            step = active_step(trace)
            result = step["result"]
            action = request["action"]
            if action == "cancel_identity" and trace["phase"] == "identity_pull":
                remove_identity_file(folder, trace)
                trace.update(next=None, status="blocked", route="app-prepare")
                result.update(status="pending", reason="设备核对已取消")
                return persist(folder, trace)
            if trace.get("phase") == "start" and action != "reply":
                raise ValueError("请先完成本次会话起点核对")
            if not trace.get("session_device") and (trace.get("phase") not in ("identity", "identity_pull") or action != "reply"):
                raise ValueError("请回 app-prepare 核对本次 Appium 会话与设备序列号")
            if action == "refine":
                if result["action_state"] != "not-sent" or trace["status"] not in ("pending", "running"):
                    raise ValueError("已发出动作时只可复查断言")
                if not trace.get("proposal") or trace["proposal"]["step"] != step["index"]:
                    raise ValueError("请先核对本步厂商建议")
                refined = dict(step["plan"], target=request["target"])
                validate(refined)
                trace.setdefault("refinements", []).append(dict(step=step["index"], original=step["plan"],
                        refined=refined, proposal=trace["proposal"]))
                step["plan"] = refined
                trace["plans"][step["index"] - 1] = refined
                trace.update(status="running", route=None)
                source(trace, "before")
                return persist(folder, trace)
            if action == "propose":
                if request.get("confirmed") is not True:
                    raise ValueError("请先确认本步向所选厂商发送的原文")
                raw = request["raw"]
                if trace["evidence_kind"] == "simulated":
                    suggestion = request["simulation_response"]["choices"][0]["message"]["content"]
                else:
                    suggestion = ask_provider(request["endpoint"], request["model"], raw)
                if not isinstance(suggestion, str) or not suggestion.strip():
                    raise ValueError("厂商建议为空")
                trace["proposal"] = dict(raw=raw, suggestion=suggestion, model=request["model"], step=step["index"],
                                         use="仅供下一步观察或定位", evidence_kind=trace["evidence_kind"])
                trace["model_enabled"] = True
                save_json(folder / "report.json", trace)
                return dict(proposal=trace["proposal"], report=str(folder / "report.json"))
            if action == "recheck":
                if trace["phase"] == "verify":
                    verify_receipt(folder, trace)
                    return persist(folder, trace)
                if trace["status"] != "pending" or result["action_state"] not in ("sent", "observed", "not-sent"):
                    raise ValueError("请恢复起点或继续当前工具调用")
                step.setdefault("attempts", []).append(dict(plan=step["plan"], result=dict(result)))
                result.update(actual=None, reason="")
                result.pop("first_call", None)
                trace.update(status="running", route=None, verification=None)
                source(trace, "before" if result["action_state"] == "not-sent" else "after")
            elif action == "reply":
                call = trace.get("next")
                if not call or request["token"] != call["token"] or request["tool"] != call["tool"]:
                    raise ValueError("回执不属于当前待处理调用")
                trace["next"] = None
                at = datetime.now(timezone.utc).isoformat()
                number = len(trace["calls"]) + 1
                if ("first_call" not in result or trace["phase"] == "before"
                        or (trace["phase"] == "after" and result.get("actual") is not None)):
                    result["first_call"] = number
                result.update(observed_at=at, last_call=number)
                entry = dict(step=step["index"], phase=trace["phase"], observed_at=at, **call)
                trace["calls"].append(entry)
                # Bind the independent value to its locator and original receipt.
                if trace.get("task_id") and trace["phase"] not in ("identity", "identity_pull"):
                    name = "receipt-" + str(len(trace["calls"])) + ".json"
                    save_json(folder / name, request["receipt"])
                    entry.update(receipt_file=name, source="Appium MCP",
                                 receipt_sha256=hashlib.sha256((folder / name).read_bytes()).hexdigest())
                try:
                    if trace["phase"] == "identity_pull":
                        remove_identity_file(folder, trace)  # The pull finished. Clean even when the receipt is an error.
                    if trace["phase"] == "fault_tree":
                        from .task_capture import raw_tree
                        observation = result["fault_observation"]
                        raw = raw_tree(request["receipt"])
                        name = f"fault-{len(trace['calls'])}.xml"
                        (folder / name).write_bytes(raw)
                        observation.update(tree=name, tree_sha256=hashlib.sha256(raw).hexdigest())
                        issue(trace, "fault_frame", "appium_screenshot", returnRawBase64=False)
                    elif trace["phase"] == "fault_frame":
                        observation = result["fault_observation"]
                        raw = step_originals.screenshot_bytes(request["receipt"])
                        name = f"fault-{len(trace['calls'])}.png"
                        (folder / name).write_bytes(raw)
                        observation.update(screenshot=name, sha256=hashlib.sha256(raw).hexdigest(), observed_at=at)
                        trace.update(status="pending", route="app-prepare" if result["action_state"] == "uncertain" else "observe")
                    elif trace["phase"].startswith(("recapture_", "confirm_recapture_")):
                        phase = trace["phase"]
                        field = phase.split("recapture_", 1)[1]
                        image_key = step_originals.IMAGE_FIELDS[field]
                        gap = result["recapture_rounds"][image_key]
                        current = payload(request["receipt"], call)
                        if isinstance(current, dict):
                            current = current.get("source")
                        if not isinstance(current, str) or hashlib.sha256(current.encode()).hexdigest() != result["artifact_sha256"][field]:
                            result[image_key] = None
                            result["artifact_sha256"].pop(image_key, None)
                            result.setdefault("image_gaps", {})[image_key] = "截图缺失 · 页面已变化"
                            raise ObservationGap("截图缺失 · 页面已变化，需安全恢复同一状态")
                        if phase.startswith("confirm_recapture_"):
                            gap["confirmed_at"] = at
                            result[image_key] = gap["candidate"]
                            result["artifact_sha256"][image_key] = gap["sha256"]
                            result["image_gaps"].pop(image_key, None)
                            store_step_frame(folder, trace, field, None, confirmed=True)
                        else:
                            gap["capture_issued"] = True
                            issue(trace, "frame_" + field, "appium_screenshot", returnRawBase64=False)
                    elif trace["phase"] in ("frame_before", "frame_evidence"):
                        store_step_frame(folder, trace, trace["phase"].removeprefix("frame_"), request["receipt"])
                    else:
                        advance(folder, trace, payload(request["receipt"], call))
                except (ValueError, RuntimeError, OSError, ET.ParseError) as exc:
                    if trace["phase"] in ("fault_tree", "fault_frame"):
                        result["fault_observation"]["gap"] = str(exc)
                        if trace["phase"] == "fault_tree":
                            issue(trace, "fault_frame", "appium_screenshot", returnRawBase64=False)
                        else:
                            trace.update(status="pending", route="observe")
                        return persist(folder, trace)
                    result.update(status="pending", reason=str(exc), actual=None)
                    if trace["phase"] in ("identity", "identity_pull", "start"):
                        trace.update(status="blocked", next=None, route="app-prepare")
                    elif trace.get("task_id") and trace.get("session_device"):
                        result["fault_observation"] = dict(moment="unknown" if result["action_state"] == "uncertain"
                                                           else "failure", observed_at=at)
                        source(trace, "fault_tree")
                        trace["status"] = "running"
                    else:
                        trace.update(status="pending", route="app-prepare" if result["action_state"] == "uncertain" else "observe")
            else:
                raise ValueError("支持 begin、reply、recheck、propose、refine")
            return persist(folder, trace)
    finally:
        lock.close()
