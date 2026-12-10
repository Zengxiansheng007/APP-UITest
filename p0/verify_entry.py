"""Offline comparison of one versioned step against its original Android UI hierarchy."""
from pathlib import Path
import xml.etree.ElementTree as ET

from . import evidence_entry
from .explore import IDENTITY, READABLE, ObservationGap, locate


def run(request: dict) -> dict:
    if type(request.get("step")) is not int:
        raise ValueError("请指定从 1 开始的单个步骤编号")
    index = evidence_entry.run(request)  # Resolve and validate the selected attempt before opening any original.
    step = index["steps"][0]
    plan = step["plan"]
    expected = request.get("expected", plan.get("expected"))
    if "expected" in request and not isinstance(expected, str):
        raise ValueError("显式对照预期须为字符串")
    source = step["artifacts"]["evidence"]
    selector, attribute = plan.get("read"), plan.get("attribute")
    verdict = dict(kind=index["kind"], attempt=index["attempt"], review_id=index["review_id"], version=index["version"],
                   step=step["index"], reviewed=step["reviewed"], read=selector, attribute=attribute,
                   report=index["report"], source=source, expected=expected, actual=None, status="pending",
                   expectation_source="request" if "expected" in request else "plan")
    try:
        if not source or source == step["artifacts"]["before"] or step["result"].get("action_state") in {"not-sent", "uncertain"}:
            raise ObservationGap("缺少本步骤操作后的独立现场原件")
        if not isinstance(expected, str) or not isinstance(index["package"], str) or not index["package"]:
            raise ObservationGap("缺少预期或本次试点应用包名")
        if (not isinstance(selector, dict) or not selector or selector.keys() - IDENTITY
                or any(not isinstance(v, str) or not v for v in selector.values())
                or not isinstance(attribute, str) or attribute not in READABLE or attribute in selector):
            raise ObservationGap("缺少独立的读值对象或有效属性")
        scope = plan.get("read_scope")
        if scope is not None and (not isinstance(scope, dict) or not scope or scope.keys() - IDENTITY
                                  or any(not isinstance(v, str) or not v for v in scope.values())):
            raise ObservationGap("读值区域缺少可复核的标识")
        node = locate(Path(source).read_bytes(), selector, index["package"], scope)
        if node.get("password") == "true" or attribute not in node:
            raise ObservationGap("控件未提供可独立核验的属性")
        actual = node[attribute]
        matches = expected == actual
        verdict.update(actual=actual, status="passed" if matches else "failed",
                       reason="现场属性与预期相符" if matches else "现场属性与预期不符")
    except (ObservationGap, ET.ParseError, OSError, LookupError) as exc:
        verdict["reason"] = str(exc)
    return verdict
