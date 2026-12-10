"""Run the selected fixed script, then rebuild its branch-owned offline report."""
from pathlib import Path

from .publication import selected
from .replay import inspect_manifest, load, replay
from . import report_entry


def run(request):
    if request.keys() == {"action", "manifest"} and request["action"] == "inspect_manifest":
        return inspect_manifest(request["manifest"])
    if request.keys() - {"root", "review_id", "version", "confirmed", "override", "model_enabled", "product_dir", "module"}:
        raise ValueError("回放仅接受用例身份、起点确认及可选的单步预期覆盖")
    if request.get("model_enabled", False) is not False:
        raise ValueError("独立回放须关闭模型")
    archive = {}
    if "product_dir" in request or "module" in request:
        from .module_report import archive_directory
        archive_directory(request)
        archive = {key: request[key] for key in ("product_dir", "module")}
    release = selected(request)
    path = replay(request["root"], request.get("confirmed"), request.get("override"))
    report = load(path)
    attempt = path.parent.name
    output = Path(release["branch"]) / "runs" / attempt / "report.html"
    rebuilt = report_entry.run(dict(root=request["root"], review_id=request["review_id"], version=request["version"],
                                    attempt=attempt, kind="replay", **(archive or {"output": str(output)})))
    return dict(status=report["status"], attempt=attempt, report=str(path), html=rebuilt["html"],
                script_sha256=report["script_sha256"], model_enabled=report["model_enabled"],
                control_outcome=report.get("control_outcome"))
