"""Deterministic Android actions and fresh UIAutomator readings, also used by replay."""
import math
from pathlib import Path
import re
import time
from uuid import uuid4
import xml.etree.ElementTree as ET

from .device import adb, encode_input_text

IDENTITY = {"resource-id", "class", "text", "content-desc", "focused", "clickable"}
READABLE = IDENTITY | {"enabled", "selected", "checked", "scrollable"}


class ObservationGap(ValueError):
    pass


class AndroidDevice:
    def __init__(self, pilot, *, transport=None):
        self.transport = transport or adb
        self.serial = pilot["serial"]
        self.package = pilot["package"]

    def command(self, *args):
        return self.transport("-s", self.serial, *args)

    def snapshot(self):
        remote = f"/data/local/tmp/p0-{uuid4().hex}.xml"
        try:
            self.command("shell", "uiautomator", "dump", remote)
            return self.command("exec-out", "cat", remote)
        finally:
            self.command("shell", "rm", "-f", remote)

    def tap(self, x, y):
        self.command("shell", "input", "tap", str(x), str(y))

    def input(self, value):
        self.command("shell", "input", "text", encode_input_text(value))


def validate(plan):
    if not isinstance(plan, dict) or plan.get("action") not in {"observe", "input", "tap"}:
        raise ValueError("操作必须为 observe、input 或 tap")
    for key in ("target", "read"):
        selector = plan.get(key)
        if (not isinstance(selector, dict) or not selector or selector.keys() - IDENTITY
                or any(not isinstance(v, str) or not v for v in selector.values())):
            raise ValueError(f"{key} 需要精确的控件标识")
    attribute = plan.get("attribute")
    if attribute not in READABLE or attribute in plan["read"]:
        raise ValueError("请选择可独立读取的属性，不能用断言属性筛选读值对象")
    if not isinstance(plan.get("expected"), str):
        raise ValueError("expected 需要填写字符串")
    timeout = plan.get("timeout_s")
    if type(timeout) not in (float, int) or not math.isfinite(timeout) or not 0 <= timeout <= 120:
        raise ValueError("timeout_s 须在 0–120 秒")
    if plan.get("on_timeout") not in ("failed", "pending"):
        raise ValueError("请选择与用例相符的超时规则 failed 或 pending")
    if plan["action"] == "input":
        encode_input_text(plan.get("value"))


def locate(raw, selector, package, scope=None):
    # Appium's UiAutomator2 source names nodes by Android class, adb dump uses "node".
    def matches(node, fields):
        return (node.get("package") == package and node.get("visible-to-user") != "false"
                and node.get("displayed") != "false" and all(node.get(k) == v for k, v in fields.items()))

    root = ET.fromstring(raw)
    if scope is not None:
        parents = [node for node in root.iter() if matches(node, scope)]
        if len(parents) != 1:
            raise ObservationGap(f"匹配到 {len(parents)} 个可见范围，需重新观察")
        root = parents[0]
    nodes = [node.attrib for node in root.iter() if (scope is None or node is not root) and matches(node, selector)]
    if len(nodes) != 1:
        raise ObservationGap(f"匹配到 {len(nodes)} 个可见业务控件，需重新观察")
    return nodes[0]


def run_step(device, plan, evidence_dir, *, previous=None):
    """Perform at most one action. Persist snapshots even for interrupted observations."""
    validate(plan)
    evidence_dir = Path(evidence_dir)
    evidence_dir.mkdir(parents=True, exist_ok=True)
    prefix = uuid4().hex
    result = dict(status="pending", expected=plan["expected"], actual=None, object=None,
                  reason="", evidence=None, before=None, action_state="not-sent")

    def capture(suffix):
        raw = device.snapshot()
        name = f"{prefix}-{suffix}.xml"
        (evidence_dir / name).write_bytes(raw)
        result["evidence"] = name
        return raw

    try:
        if previous is None:
            raw = capture("before")
            result["before"] = result["evidence"]
            target = locate(raw, plan["target"], device.package)
            result["object"] = target
            if plan["action"] == "tap":
                bounds = re.fullmatch(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]", target.get("bounds", ""))
                if not bounds:
                    raise ObservationGap("控件没有可核对的屏幕位置")
                x, y, right, bottom = map(int, bounds.groups())
                if right <= x or bottom <= y:
                    raise ObservationGap("控件可见面积为零")
                result["action_state"] = "uncertain"
                device.tap((x + right) // 2, (y + bottom) // 2)
            elif plan["action"] == "input":
                if target.get("focused") != "true":
                    raise ObservationGap("输入目标尚未获得焦点")
                result["action_state"] = "uncertain"
                device.input(plan["value"])
            result["action_state"] = "observed" if plan["action"] == "observe" else "sent"
        else:
            if previous.get("action_state") not in {"sent", "observed"}:
                raise ValueError("尚无已执行动作的现场依据")
            for field in ("before", "object", "action_state"):
                result[field] = previous[field]
        deadline = time.monotonic() + plan["timeout_s"]
        while True:
            raw = capture("after-" + uuid4().hex)
            try:
                observed = locate(raw, plan["read"], device.package)
                if plan["attribute"] not in observed or observed.get("password") == "true":
                    raise ObservationGap("控件未提供可独立核验的属性")
                result["actual"] = observed[plan["attribute"]]
                result["read_object"] = observed
                if result["actual"] == plan["expected"]:
                    result.update(status="passed", reason="")
                    return result
                result["reason"] = "当次控件值与预期不符"
            except ObservationGap as gap:
                result.update(actual=None, reason=str(gap))
                result.pop("read_object", None)
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                if result["actual"] is not None:
                    result["status"] = plan["on_timeout"]
                return result
            time.sleep(min(0.3, remaining))
    except (OSError, RuntimeError, ET.ParseError, ObservationGap) as exc:
        result.update(reason=f"回真机观察：{exc}", actual=None)
        result.pop("read_object", None)
        return result
