"""Rebuild a local Chinese report from the selected attempt's original evidence."""
import hashlib
from html import escape
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from . import evidence_entry, verify_entry


STATUS = {"passed": "通过", "failed": "不符", "pending": "待核"}
ARTIFACTS = {"before": "操作前控件树", "evidence": "操作后控件树", "screenshot": "现场截图",
             "before_screenshot": "操作前现场截图", "actual": "记录实际值", "result": "执行结果"}


def display(value):
    return escape("缺少记录" if value is None else str(value))


def link(path, label):
    return f'<a href="{escape(Path(path).as_uri(), quote=True)}">{label}</a>'


def render(report):
    parts = ['<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>Android P0 离线报告</title>',
             '<style>body{max-width:62em;margin:2em auto;padding:0 1em;font:16px/1.6 system-ui}'
             'dd,p{overflow-wrap:anywhere}a{margin-right:1em}section{border-top:1px solid #aaa}</style>',
             '<h1>Android P0 离线报告</h1><dl>']
    fields = {"类型": report["kind"], "尝试编号": report["attempt"], "用例": report["review_id"],
              "用例版本": report["version"], "脚本 SHA-256": report["script_sha256"],
              "本次运行状态（原记录）": report["recorded_status"], "模型启用（原记录）": report["model_enabled"],
              "离线复核": STATUS[report["status"]], **report["environment"]}
    for label, value in fields.items():
        parts.append(f"<dt>{label}</dt><dd>{display(value)}</dd>")
    parts.extend(["</dl>", link(report["report"], "尝试原始报告")])
    if report["start_screenshot"]:
        parts.append(link(report["start_screenshot"], "起点截图"))
    for step in report["steps"]:
        parts.extend([f'<section><h2>步骤 {step["index"]} · {STATUS[step["status"]]}</h2>',
                      f'<p>操作　{display(step["reviewed"].get("action"))}</p>',
                      f'<p>评审预期　{display(step["reviewed"].get("expected"))}</p>',
                      f'<p>本次预期　{display(step["expected"])}</p>',
                      f'<p>独立实际值　{display(step["actual"])}</p>',
                      f'<p>执行时记录值　{display(step["recorded_actual"])}</p>',
                      f'<p>判定依据　{display(step["reason"])}</p>'])
        for key, path in step["artifacts"].items():
            if path:
                parts.append(link(path, ARTIFACTS[key]))
        if step["missing"]:
            parts.append("<p>缺少　" + "、".join(ARTIFACTS[k] for k in step["missing"]) + "</p>")
        parts.append("</section>")
    return "\n".join(parts) + "\n</html>"


def publish(target, body):
    """Publish a complete new file, or reuse the identical result of a previous build."""
    target.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=target.parent, delete=False) as tmp:
        staging = Path(tmp.name)
    try:
        staging.write_bytes(body)
        try:
            if os.name == "nt":
                staging.rename(target)  # Windows rename publishes atomically and refuses to replace a file.
            else:
                os.link(staging, target)
        except FileExistsError:
            if target.read_bytes() != body:
                raise ValueError("报告输出路径已有其他内容，请指定新的 HTML 文件")
    finally:
        staging.unlink(missing_ok=True)


def run(request: dict) -> dict:
    if any(key in request for key in ("action", "task_id", "attempts", "product_dir", "module")):
        from .module_report import run as module_report
        return module_report(request)
    if request.keys() - {"root", "kind", "attempt", "review_id", "version", "output"}:
        raise ValueError("报告按完整尝试重建，请仅指定尝试身份和可选输出路径")
    index = evidence_entry.run(request)
    raw = json.loads(Path(index["report"]).read_bytes())
    pilot = raw.get("pilot") or {}
    start = raw.get("start") or {}
    kind = {"simulated": "模拟设备", "live": "现场采集"}.get(pilot.get("evidence_kind"), "历史原件（无类型字段）")
    metadata = {"证据类型": kind, "APK 文件": pilot.get("apk"), "绑定 APK SHA-256": pilot.get("apk_sha256"),
                "绑定应用版本": pilot.get("version"), "包名": index["package"], "绑定设备": pilot.get("serial"),
                "起点设备": start.get("serial"), "起点应用版本": start.get("version"),
                "起点 APK SHA-256": start.get("apk_sha256")}
    steps = []
    for entry in index["steps"]:
        verdict = verify_entry.run(dict(request, step=entry["index"]))
        steps.append(dict(index=entry["index"], reviewed=entry["reviewed"], artifacts=entry["artifacts"],
                          missing=entry["missing"], recorded_actual=entry["actual"], actual=verdict["actual"],
                          expected=verdict["expected"], status=verdict["status"], reason=verdict["reason"]))
    statuses = {step["status"] for step in steps}
    status = "failed" if "failed" in statuses else "passed" if statuses == {"passed"} else "pending"
    report = dict(index, steps=steps, status=status, environment=metadata, recorded_status=raw.get("status"),
                  script_sha256=raw.get("script_sha256"), model_enabled=raw.get("model_enabled"))
    root = Path(request["root"]).resolve()
    body = render(report).encode("utf-8")
    name = f'{index["kind"]}-{index["attempt"]}-{hashlib.sha256(body).hexdigest()[:16]}.html'
    target = Path(request.get("output", root / "rebuilt-reports" / name)).resolve()
    if target.suffix.lower() != ".html" or any(target.is_relative_to(root / group)
                                               for group in evidence_entry.COLLECTIONS.values()):
        raise ValueError("请选择原件目录以外的 HTML 报告路径")
    publish(target, body)
    return dict(report, html=str(target))
