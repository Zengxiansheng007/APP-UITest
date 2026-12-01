"""Inspect a published exploration, then freeze the engineer-reviewed steps once."""
from pathlib import Path
import re

from .publication import read_active
from .replay import freeze, inspect_trace, load


def selected(request):
    release = read_active(request["root"])
    packet = release["handoff"]
    if (type(request["version"]) is not int or request["version"] != packet["version"]
            or request["review_id"] != packet["review_id"]):
        raise ValueError("所选用例或版本与生效发布不符")
    return release


def run(request):
    release = selected(request)
    root = Path(request["root"]).resolve()
    attempt = request["attempt"]
    if not isinstance(attempt, str) or not re.fullmatch(r"[a-zA-Z0-9_-]+", attempt):
        raise ValueError("请选择当前试点的探索编号")
    report = root / "explorations" / attempt / "report.json"
    if request["action"] == "inspect":
        trace, bindings = inspect_trace(root, report)
        return dict(steps=trace["steps"], bindings=bindings, evidence_kind=trace["evidence_kind"],
                    review_id=request["review_id"], version=request["version"], branch=release["branch"])
    if request["action"] != "freeze" or not isinstance(request.get("reviewed_bindings"), dict):
        raise ValueError("请先 inspect 并提交对应的 reviewed_bindings 和逐步复核说明")
    script = freeze(root, report, request["approvals"], reviewed_bindings=request["reviewed_bindings"])
    manifest = script.with_name("manifest.json")
    return dict(script=str(script), manifest=str(manifest), script_sha256=load(manifest)["script_sha256"])

