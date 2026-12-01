"""Drive an Appium MCP exploration one correlated call and receipt at a time."""
import json
import hashlib
from pathlib import Path
import re
import sqlite3
import time
from uuid import uuid4
import xml.etree.ElementTree as ET

from . import prepare_entry, verify_entry
from .explore import ObservationGap, locate, validate
from .exploration import load_json, save_json
from .explore_model import ask_provider
from .publication import read_active

PREFIX = "mcp__appium_mcp__"
W3C_ID = "element-6066-11e4-a52e-4f735466cecf"


def payload(receipt):
    if not isinstance(receipt, dict) or receipt.get("isError"):
        raise ObservationGap("Appium MCP 调用失败，请检查会话、权限及连接")
    value = receipt.get("structuredContent")
    if value is None:
        pieces = [item["text"] for item in receipt.get("content", []) if item.get("type") == "text"]
        if not pieces:
            raise ObservationGap("工具未返回文本或结构化读数")
        value = "\n".join(pieces)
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
    trace = dict(status="running", formal=True, evidence_kind=preparation["evidence_kind"],
                 session=session, pilot=preparation["pilot"], start=prepare_entry.capture_start(preparation["observation"], folder),
                 plans=plans, steps=[], calls=[], model_enabled=False,
                 manifest_sha256=packet["publication"]["manifest_sha256"],
                 review=dict(id=packet["review_id"], version=packet["version"], state="final", case=case))
    start_step(trace)
    return persist(folder, trace)


def persist(folder, trace):
    report = folder / "report.json"
    save_json(report, trace)
    result = active_step(trace)["result"]
    return dict(attempt=folder.name, report=str(report), status=trace["status"], next=trace.get("next"),
                step=active_step(trace)["index"], result=result, verification=trace.get("verification"),
                route=trace.get("route"), proposal=trace.get("proposal"))


def advance(folder, trace, value):
    phase = trace["phase"]
    step = active_step(trace)
    plan, result = step["plan"], step["result"]
    if phase == "identity":
        identity = value if isinstance(value, dict) else {}
        identifiers = [identity[key] for key in ("udid", "serial", "serialNumber", "realDeviceSerial")
                       if isinstance(identity.get(key), str) and identity[key]]
        trace["identity_check"] = dict(sessionId=trace["session"], expected_serial=trace["pilot"]["serial"],
                                       observed_serials=identifiers)
        if not identifiers or any(identifier != trace["pilot"]["serial"] for identifier in identifiers):
            raise ObservationGap("Appium 会话未返回与试点设备一致的序列号")
        trace["session_device"] = dict(sessionId=trace["session"], serial=identifiers[0])
        source(trace, "before")
    elif phase in ("before", "after"):
        raw = value.get("source") if isinstance(value, dict) else value
        if not isinstance(raw, str):
            raise ObservationGap("缺少当次原始控件树")
        name = f"{step['index']}-{phase}-{uuid4().hex}.xml"
        original = raw.encode("utf-8")
        (folder / name).write_bytes(original)
        before = phase == "before"
        field = "before" if before else "evidence"
        result[field] = name
        result["artifact_sha256"] = {**result.get("artifact_sha256", {}),
                                     field: hashlib.sha256(original).hexdigest()}
        selector = plan["target" if before else "read"]
        obj = locate(raw, selector, trace["pilot"]["package"])
        if not before and (plan["attribute"] not in obj or obj.get("password") == "true"):
            raise ObservationGap("缺少可独立核验的属性")
        result["object" if before else "read_object"] = obj
        lookup(trace, "target" if before else "reader", selector)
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
    trace.update(phase="verified", status=status, route=None if status == "passed" else "observe")
    if status == "passed" and len(trace["steps"]) < len(trace["plans"]):
        trace["status"] = "running"
        start_step(trace)


def run(request: dict) -> dict:
    root = Path(request["root"]).resolve(strict=True)
    release = read_active(root)
    packet = release["handoff"]
    if (request["review_id"], request["version"]) != (packet["review_id"], packet["version"]):
        raise ValueError("指定版本与发布清单不符，请回双评审与交接")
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
            if not trace.get("session_device") and (trace.get("phase") != "identity" or action != "reply"):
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
                trace.update(status="running", route=None, verification=None)
                source(trace, "before" if result["action_state"] == "not-sent" else "after")
            elif action == "reply":
                call = trace.get("next")
                if not call or request["token"] != call["token"] or request["tool"] != call["tool"]:
                    raise ValueError("回执不属于当前待处理调用")
                trace["next"] = None
                trace["calls"].append(dict(step=step["index"], **call))
                try:
                    advance(folder, trace, payload(request["receipt"]))
                except (ObservationGap, ET.ParseError) as exc:
                    result.update(status="pending", reason=str(exc), actual=None)
                    if trace["phase"] == "identity":
                        trace.update(status="blocked", route="app-prepare")
                    else:
                        trace.update(status="pending", route="app-prepare" if result["action_state"] == "uncertain" else "observe")
            else:
                raise ValueError("支持 begin、reply、recheck、propose、refine")
            return persist(folder, trace)
    finally:
        lock.close()
