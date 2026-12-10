"""Read-only recapture of one source step. The original attempt stays immutable."""
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import sqlite3
from uuid import uuid4
import xml.etree.ElementTree as ET

from . import device
from .exploration import load_json, save_json
from .review import ReviewStore
from .step_originals import screenshot_bytes


TREES = {"screenshot": "evidence", "before_screenshot": "before"}


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def source_ref(row, attempt, review_id, version, kind, field):
    # Seal the specific historical step, including its original verdict and independent reading.
    evidence = [row[key] for key in ("reviewed", "plan", "result", "sha256")]
    return dict(attempt=attempt, review_id=review_id, version=version, step=row["index"], field=field,
                evidence_kind=kind, tree_sha256=row["sha256"].get(TREES[field]),
                step_sha256=digest(json.dumps(evidence, ensure_ascii=False, sort_keys=True).encode("utf-8")))


def checked_file(folder, name):
    path = folder / name
    if path.resolve() != path:
        raise ValueError("补图原件路径不属于本尝试")
    return path


def receipt_parent(root, attempt, step):
    # Keep native Windows paths short; every receipt also carries the full source identity.
    return root / "recaptures" / digest(f"{attempt}/{step}".encode("ascii"))[:20]


def view(folder, state, source):
    result = dict(attempt=folder.name, source=source, field=source["field"], status=state["status"],
                  evidence_kind=source["evidence_kind"], report=str(folder / "receipt.json"),
                  next=state.get("next"), reason=state.get("reason"), screenshot=None)
    result.update(started_at=state.get("started_at"), observed_at=state.get("observed_at"))
    if state["source"] != source or state.get("attempt") != folder.name:
        return dict(result, status="gap", next=None, reason="原步骤依据已变化")
    if state["status"] == "captured":
        try:
            for name in ("current.xml", "confirm.xml", "original.png"):
                path = checked_file(folder, name)
                actual = digest(path.read_bytes())
                if actual != state["hashes"][name] or (name.endswith(".xml") and actual != source["tree_sha256"]):
                    raise ValueError("补图或同状态控件树已变化")
            result.update(screenshot=str(folder / "original.png"), sha256=state["hashes"]["original.png"])
        except (ValueError, OSError, KeyError) as exc:
            result.update(status="gap", reason=str(exc))
    return result


def describe_gap(row, root, attempt, review_id, version, trace):
    # An XML reread must agree with the stored independent reading and its reviewed expectation.
    status = row["result"].get("status")
    read = row["actual"]
    supported = (row["result"].get("action_state") in ("sent", "observed") and
                 any(item["value_read"] for item in row["controls"]["evidence"]) and
                 ((status == "passed" and read == row["expected"]) or
                  (status == "failed" and read != row["expected"])))
    image_gaps = [field for field in TREES if not row["artifacts"][field]]
    row.update(business_status=status if supported else "pending", supplements=[],
               image_gaps=image_gaps, image_status="证据待补" if image_gaps else "原图可查")
    parent = receipt_parent(root, attempt, row["index"])
    if parent.resolve() != parent or not parent.is_dir():
        return
    for folder in sorted(parent.iterdir()):
        if not re.fullmatch("[a-f0-9]{20}", folder.name) or folder.resolve() != folder:
            continue
        path = folder / "receipt.json"
        if not path.is_file() or path.resolve() != path:
            continue
        try:
            state = load_json(path)
            source = source_ref(row, attempt, review_id, version, trace.get("evidence_kind"), state["source"]["field"])
            row["supplements"].append(view(folder, state, source))
        except (OSError, ValueError, KeyError, TypeError) as exc:
            row["supplements"].append(dict(attempt=folder.name, status="gap", reason=str(exc), screenshot=None))


def advance(folder, state, row, index, request, issue, payload):
    call = state["next"]
    if not call or (request.get("token"), request.get("tool")) != (call["token"], call["tool"]):
        raise ValueError("回执不属于本次补图的当前调用")
    phase = state["phase"]
    state["calls"].append(call)
    state["next"] = None
    try:
        if phase == "frame":
            raw = screenshot_bytes(request["receipt"])
            state["observed_at"] = datetime.now(timezone.utc).isoformat()
            checked_file(folder, "original.png").write_bytes(raw)
            state["hashes"]["original.png"] = digest(raw)
            issue(state, "confirm", "appium_get_page_source", saveToFile=False)
            return
        value = payload(request["receipt"], call)
        if phase == "identity":
            identifiers = [value.get(key) for key in ("udid", "serial", "serialNumber", "realDeviceSerial")
                           if isinstance(value, dict) and value.get(key)]
            previous = state.get("verified_session")
            same_session = (isinstance(value, dict) and value.get("androidId") and
                            previous == dict(sessionId=state["session"], serial=index["pilot"]["serial"]))
            if not (set(identifiers) == {index["pilot"]["serial"]} or (not identifiers and same_session)):
                raise ValueError("补图会话未证实绑定设备")
            issue(state, "current", "appium_get_page_source", saveToFile=False)
            return
        xml = value.get("source") if isinstance(value, dict) else value
        if not isinstance(xml, str):
            raise ValueError("缺少当次页面控件树")
        ET.fromstring(xml)
        raw = xml.encode("utf-8")
        name = phase + ".xml"
        checked_file(folder, name).write_bytes(raw)
        state["hashes"][name] = digest(raw)
        if row["result"].get("action_state") == "uncertain":
            raise ValueError("已查询当前状态，原提交送达未知，需核清交易结果；保留缺口")
        if not row["artifacts"][TREES[state["source"]["field"]]] or digest(raw) != state["source"]["tree_sha256"]:
            raise ValueError("当前控件树与原步骤状态无法核实一致")
        if index["evidence_kind"] == "live" and phase == "current":
            observed = device.observe(index["pilot"], page_source=raw)
            if any(observed[key] != index["pilot"][key] for key in ("serial", "package", "version", "apk_sha256")):
                raise ValueError("当前设备或应用与原试点不符")
        if phase == "current":
            issue(state, "frame", "appium_screenshot", returnRawBase64=False)
        else:
            state["status"] = "captured"
    except (ValueError, OSError, RuntimeError, ET.ParseError) as exc:
        state.update(status="gap", reason=str(exc))


def run(request, root, packet, issue, payload):
    from . import evidence_entry
    if type(request.get("step")) is not int:
        raise ValueError("请指定原缺图步骤")
    index = evidence_entry.run(dict(kind="exploration", **{
        k: request[k] for k in ("root", "review_id", "version", "attempt", "step")
    }))
    row, = index["steps"]
    if (not row["source"] or index["pilot"] != device.load_pilot(root) or
            index["evidence_kind"] not in ("live", "simulated")):
        raise ValueError("原尝试、设备或证据类型无法绑定")
    trace = load_json(Path(index["report"]))
    latest = ReviewStore(root).get(index["review_id"])
    if (trace.get("manifest_sha256") != packet["publication"]["manifest_sha256"]
            or latest["version"] != index["version"] or latest["case"] != packet["case"]):
        raise ValueError("用例已修订，请从新版起点完整复验")
    parent = receipt_parent(root, index["attempt"], row["index"])
    if parent.resolve() != parent:
        raise ValueError("补图目录超出试点范围")
    field = request.get("field", "screenshot")
    if field not in TREES:
        raise ValueError("请选择操作前或结果页原图")
    source = source_ref(row, index["attempt"], index["review_id"], index["version"], index["evidence_kind"], field)
    if request["action"] == "recapture":
        if row["artifacts"][field] and not str(request.get("unreadable_reason") or "").strip():
            raise ValueError("原图已存在，请说明无法判读的具体原因")
        session = request.get("sessionId")
        reason = request.get("unrecoverable_reason")
        if reason is not None and (not isinstance(reason, str) or not reason.strip()):
            raise ValueError("无法安全恢复时请填写具体原因")
        context = request.get("context") or {}
        if not reason and any(context.get(key) != index["pilot"][key] for key in ("role", "data")):
            reason = "当前角色或测试数据与原步骤不符，无法安全恢复"
        if not reason and (not isinstance(session, str) or not session.strip()):
            raise ValueError("缺少补图会话或无法安全恢复的具体原因")
        if not reason and row["result"].get("recapture_rounds", {}).get(field, {}).get("capture_issued"):
            raise ValueError("原缺口在离页前已补采一轮")
        parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(checked_file(parent, "rounds.db"))) as lock, lock:
            lock.execute("BEGIN IMMEDIATE")
            for item in parent.iterdir():
                receipt = item / "receipt.json"
                if item.is_dir() and receipt.is_file() and receipt.resolve() == receipt:
                    old = load_json(receipt)
                    if old["source"] == source and old.get("session") and (old.get("calls") or old.get("next")):
                        return view(item, old, source)
            return begin_supplement(parent, source, session, reason, context, trace, request, issue)
    supplement = request.get("supplement")
    if not isinstance(supplement, str) or not re.fullmatch("[a-f0-9]{20}", supplement):
        raise ValueError("请选择原缺口关联的补图尝试")
    folder = parent / supplement
    path = checked_file(folder, "receipt.json")
    if not path.is_file():
        raise ValueError("本步骤查不到该次补图")
    with closing(sqlite3.connect(checked_file(folder, "coordination.sqlite3"))) as lock, lock:
        lock.execute("BEGIN IMMEDIATE")
        state = load_json(path)
        if state["source"] != source or state["attempt"] != folder.name or state["status"] != "running":
            raise ValueError("本次补图已结束或原步骤依据已变化")
        advance(folder, state, row, index, request, issue, payload)
        save_json(path, state)
        return view(folder, state, source)


def begin_supplement(parent, source, session, reason, context, trace, request, issue):
    folder = parent / uuid4().hex[:20]
    folder.mkdir(parents=True)
    state = dict(attempt=folder.name, source=source, session=session, status="running", calls=[], hashes={},
                 started_at=datetime.now(timezone.utc).isoformat(),
                 context=context, verified_session=trace.get("session_device"),
                 unreadable_reason=request.get("unreadable_reason"))
    if reason:
        state.update(status="gap", reason=reason)
    else:
        issue(state, "identity", "appium_mobile_device_info", action="info")
    save_json(folder / "receipt.json", state)
    return view(folder, state, source)
