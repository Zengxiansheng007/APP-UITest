"""Retain the unmodified Appium frame paired with each step hierarchy."""
import hashlib
import json
from pathlib import Path
import re
import xml.etree.ElementTree as ET

from .prepare_entry import validate_screenshot


IMAGE_FIELDS = {"before": "before_screenshot", "evidence": "screenshot"}


def screenshot_bytes(receipt):
    """Appium MCP saves the full-size capture on the host and returns its location."""
    if not isinstance(receipt, dict) or receipt.get("isError"):
        raise ValueError("Appium 截图失败")
    value = receipt.get("structuredContent") or next(
        (block.get("text") for block in receipt.get("content", []) if block.get("type") == "text"), None)
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            match = re.fullmatch(r"Screenshot saved successfully to: (.+?\.png)", value.strip(), re.I)
            value = match[1].strip() if match else value.strip()
    if isinstance(value, dict):
        details = value.get("screenshot", value)
        value = (details.get("filepath") or details.get("path")) if isinstance(details, dict) else None
    if not isinstance(value, str) or "\n" in value or "\r" in value:
        raise ValueError("截图回执缺少本次 PNG 路径")
    path = Path(value)
    if not path.is_absolute() or path.suffix.lower() != ".png" or not path.is_file():
        raise ValueError("截图回执的 PNG 原件无法打开")
    raw = path.read_bytes()
    validate_screenshot(raw)
    return raw


def image_name(tree_digest, image_digest):
    pair = f"{tree_digest}:{image_digest}".encode("ascii")
    return "state-" + hashlib.sha256(pair).hexdigest()[:32] + ".png"  # Keep Windows attempt paths short.


def capture_original(folder, step, field, receipt):
    result = step["result"]
    key = IMAGE_FIELDS[field]
    result[key] = None  # A recheck may present a different state, even when its frame is missing.
    result["artifact_sha256"].pop(key, None)
    try:
        raw = screenshot_bytes(receipt)
        digest = hashlib.sha256(raw).hexdigest()
        name = image_name(result["artifact_sha256"][field], digest)
        path = folder / name
        try:
            with path.open("xb") as stream:
                stream.write(raw)
        except FileExistsError:
            if path.is_symlink() or path.read_bytes() != raw:
                raise ValueError("相同状态的历史原图已变更")
        result[key] = name
        result["artifact_sha256"][key] = digest
        result.setdefault("image_gaps", {}).pop(key, None)
    except (OSError, ValueError) as exc:
        result.setdefault("image_gaps", {})[key] = str(exc)


def control_attributes(node):
    attrs = dict(node.attrib)
    if attrs.get("password") == "true":
        attrs.pop("text", None)
        attrs.pop("content-desc", None)
    return attrs


def field_binding(node, parent, visible):
    target_id = node.get("resource-id")
    labels = [item for item in visible if target_id and
              (item.get("labelFor") or item.get("label-for")) == target_id and item.get("text")]
    basis = "labelFor"
    siblings = [] if parent is None else [item for item in parent if item in visible]
    if not labels:
        labels = [item for item in siblings if item.get("class") == "android.widget.TextView"
                  and item.get("clickable") != "true" and item.get("text")]
        inputs = [item for item in siblings if item.get("class") == "android.widget.EditText"]
        if inputs != [node]:
            labels = []
        basis = "同一容器唯一标签与输入框"
    if len(labels) != 1:
        return None
    return dict(field=control_attributes(node), label=control_attributes(labels[0]),
                scope=control_attributes(parent) if parent is not None else {}, basis=basis)


def describe_controls(entry, package):
    """Derive field relationships and use from each integrity-checked hierarchy."""
    result, plan = entry["result"], entry["plan"]
    controls = {"before": [], "evidence": []}
    gaps = []
    binding = None
    for field in controls:
        path = entry["artifacts"][field]
        if not path:
            continue
        try:
            tree = ET.fromstring(Path(path).read_bytes())
        except (ET.ParseError, OSError):
            gaps.append(f"{field} 控件树无法读取")
            continue
        visible = [item for item in tree.iter() if item.get("package") == package and
                   item.get("visible-to-user") != "false" and item.get("displayed") != "false"]
        parents = {child: parent for parent in tree.iter() for child in parent}
        before = field == "before"
        target = result.get("object" if before else "read_object")
        selector = plan.get("target" if before else "read") or {}
        scope = plan.get("target_scope" if before else "read_scope")
        candidates = visible
        if scope:
            regions = [node for node in visible if all(node.get(k) == v for k, v in scope.items())]
            candidates = ([node for node in regions[0].iter() if node in visible and node is not regions[0]]
                          if len(regions) == 1 else [])
        matches = [node for node in candidates if selector and all(node.get(k) == v for k, v in selector.items())]
        for node in visible:
            matched = matches == [node] and node.attrib == target
            acted = before and matched and result.get("action_state") == "sent"
            read = (not before and matched and entry["actual"] is not None and
                    node.get(plan.get("attribute")) == entry["actual"])
            controls[field].append(dict(attributes=control_attributes(node),
                                        usage="已实操验证" if acted or read else "仅观察",
                                        action_sent=acted, value_read=read))
            if matched and before and (plan.get("action") == "input" or node.get("class") == "android.widget.EditText"):
                binding = field_binding(node, parents.get(node), visible)
                if binding is None:
                    gaps.append("无法从操作前控件树唯一对应可见标签与目标输入框")
    if result.get("reason") and result.get("status") == "pending":
        gaps.append(result["reason"])
    entry.update(controls=controls, field_relation=binding, attribute_gaps=gaps)
