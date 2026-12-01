"""Select a pilot and compare current evidence against its recoverable starting point."""
from pathlib import Path
import hashlib
from uuid import uuid4
from . import device


def check(request: dict) -> dict:
    kind = request["evidence_kind"]
    if kind not in ("simulated", "live"):
        raise ValueError("请选择 simulated 或 live 证据")
    root = Path(request["root"])
    action = request["action"]
    if action == "bind":
        pilot = device.pilot_record(request["pilot"], kind)
        if (root / "pilot.json").exists() and device.load_pilot(root) != pilot:
            raise ValueError("该目录已绑定另一试点，请为不同绑定使用新目录")
    elif action == "recheck":
        pilot = device.load_pilot(root)
    else:
        raise ValueError("请选择 bind 或 recheck")
    if pilot.get("evidence_kind", "live") != kind:
        raise ValueError("起点核对必须使用已绑定的证据类型")

    differences = []
    if device.apk_digest(pilot["apk"]) != pilot["apk_sha256"]:
        differences.append("APK 文件已变更，请重新绑定")
    observed = request["observation"] if kind == "simulated" else device.observe(pilot)
    if not isinstance(observed, dict) or not isinstance(observed.get("texts"), list):
        raise ValueError("页面观察必须包含可见文字列表 texts")
    differences.extend(device.check_start(pilot, observed))
    context = request.get("context", {})
    for key in ("role", "data", "start_state"):
        if context.get(key) != pilot[key]:
            actual = context.get(key) or "未核对"
            differences.append(f"{device.FIELDS[key]}：预期 {pilot[key]}，实际 {actual}")
    return dict(status="blocked" if differences else "ready", evidence_kind=kind,
                pilot=pilot, observation=observed, differences=differences, recovery=pilot["recovery"])


def capture_start(observed, folder):
    png = observed.get("screenshot")
    if not isinstance(png, bytes):
        return observed
    path = folder.resolve() / "start.png"
    path.write_bytes(png)
    return dict(observed, screenshot=dict(file=str(path), sha256=hashlib.sha256(png).hexdigest()))


def run(request: dict) -> dict:
    result = check(request)
    root = Path(request["root"])
    if isinstance(result["observation"].get("screenshot"), bytes):
        folder = root / "preparations" / uuid4().hex
        folder.mkdir(parents=True)
        result.update(attempt=folder.name, observation=capture_start(result["observation"], folder))
    if request["action"] == "bind" and result["status"] == "ready":
        device.persist_binding(root, result["pilot"])
    return result
