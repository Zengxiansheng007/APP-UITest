"""Archive a task's derived evidence by product and primary module."""
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime
import base64
import hashlib
from html import escape
import json
from pathlib import Path
import re
import sqlite3

from . import report_entry, task_evidence
from .legacy_evidence import merge_attempts
from tempfile import NamedTemporaryFile


STATUS = {"passed": "业务通过", "failed": "业务不符", "pending": "待验证", "observed": "实际观察",
          "unexecuted": "未执行", "interrupted": "已中断", "completed": "已收尾", "blocked": "阻塞",
          "running": "进行中", "not_executed": "未执行"}
ROLE = {"assertion": "断言图", "context": "上下文图"}
DECISION = {"keep": "保留", "duplicate": "重复", "exclude": "无关", "review": "待核"}
MOMENT = {"before": "操作前", "start": "起点", "result": "操作结果", "failure": "失败", "after": "操作后",
          "pre_submit": "提交前", "supplement": "补采", "recapture": "补采", "timeout": "超时",
          "keyframe": "录像关键帧", "unknown": "结果未知"}
ASSET = re.compile(r'src="(assets/([0-9a-f]{64})\.(png|jpeg|jpg|webp))"')
FORMAT = '<meta name="generator" content="app-report/module-v1">'
VIDEO_COVERAGE_NOTE = "该步骤的录像覆盖未核实"


def string(value):
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False, indent=2)
    return "未记录" if value is None else str(value)


def html(value):
    return escape(string(value), quote=True)


def fields(pairs):
    rows = [f"<dt>{html(label)}</dt><dd>{html(value)}</dd>" for label, value in pairs if value not in ("", None, [], {})]
    return "<dl>" + "".join(rows) + "</dl>" if rows else ""


def original(path, label, video_offset_ms=None):
    if not path:
        return ""
    url = Path(path).as_uri()
    if type(video_offset_ms) in (float, int) and video_offset_ms >= 0:
        url += f"#t={video_offset_ms / 1000:g}"
    return f'<a class="original" href="{html(url)}">{html(label)}</a>'


def safe_component(name):
    if (not isinstance(name, str) or not name.strip() or name != name.strip() or name in (".", "..")
            or name.endswith(".") or re.search(r'[<>:"/\\|?*\x00-\x1f]', name) or Path(name).is_reserved()):
        raise ValueError("请核实产品目录、任务编号和主测模块")
    return name


def archive_directory(index):
    if not index.get("product_dir") or not Path(index["product_dir"]).is_absolute():
        raise ValueError("请核实产品绝对目录与主测模块后归档")
    directory = Path(index["product_dir"]).resolve() / "report" / safe_component(index.get("module"))
    if directory.resolve() != directory:
        raise ValueError("主测模块归档目录已重定向")
    return directory


def snapshot_image(image, directory):
    path = Path(image["display_path"])
    suffix = path.suffix.lower()
    if suffix not in (".png", ".jpg", ".jpeg", ".webp"):
        raise ValueError("代表图格式未知")
    body = path.read_bytes()
    digest = hashlib.sha256(body).hexdigest()
    if digest != image["sha256"]:
        raise ValueError("代表图自索引建立后已变化")
    target = directory / "assets" / (digest + suffix)
    if target.resolve() != target:
        raise ValueError("归档资源路径已重定向")
    if not target.is_file() or target.read_bytes() != body:
        report_entry.publish(target, body)
    return "assets/" + target.name


def show_attempt(observation, directory):
    ident = observation["attempt_id"]
    status = observation.get("business_status", "pending")
    actual = observation.get("actual")
    rows = [f'<section class="attempt" data-label="{html(ident)}"><h3>{html(STATUS.get(status,status))}</h3>',
            fields([("尝试编号", ident), ("观察时点", observation.get("observed_at")),
                    ("实际读值", actual if actual is not None else "未取得"),
                    ("本次预期", observation.get("expected")), ("判定依据", observation.get("business_reason")),
                    ("证据类型", {"simulated":"模拟设备", "live":"真机采集"}.get(observation.get("evidence_kind"), observation.get("evidence_kind"))),
                    ("应用版本", observation.get("app_version")), ("会话", observation.get("sessionId")),
                    ("采集来源", observation.get("source")), ("原缺口", observation.get("source_gap")),
                    ("补采记录", observation.get("recapture")), ("原缺口的补采结果", observation.get("supplements")), ("设备", observation.get("device"))])]
    if gaps := observation.get("evidence_gaps"):
        rows.append("<h4>证据缺项</h4><ul>" + "".join(f"<li>{html(gap)}</li>" for gap in gaps) + "</ul>")
    images = observation.get("images", [])
    rows.append('<div class="gallery">')
    for image in images:
        if not image.get("display_path"):
            continue
        caption = f'{ROLE.get(image.get("role"),"待核图")} · {MOMENT.get(image.get("moment"),image.get("moment"))}'
        rows.append(f'<figure><button type="button" class="zoom" aria-label="放大{html(caption)}">'
                    f'<img loading="lazy" decoding="async" src="{snapshot_image(image, directory)}" alt="{html(caption)}"></button>'
                    f'<figcaption>{html(caption)}</figcaption></figure>')
    rows.append("</div>")
    artifacts = observation.get("artifacts") or {}
    rows.append("<details><summary>原件、观察时点与筛选理由</summary><ul>")
    for image in images:
        desc = [DECISION.get(image.get("decision"), "待核"), image.get("reason"), image.get("source_gap")]
        if image.get("classification_reason") != image.get("reason"):
            desc.append(image.get("classification_reason"))
        refs = [original(image.get("original"), "本次出现的原图")]
        if (offset := image.get("offset_s")) is not None:
            desc.append(f"原片 {offset} 秒（{image.get('offset_basis') or '时间依据未登记'}）")
            refs.append(original(artifacts.get("video", {}).get("path"), f"定位原片 · {VIDEO_COVERAGE_NOTE}", float(offset) * 1000))
        rows.append("<li>" + " · ".join([html(x) for x in desc if x] + [ref for ref in refs if ref]) + "</li>")
    labels = {"evidence": "操作后控件树", "before": "操作前控件树", "receipt": "动作回执", "video": f"原始录像 · {VIDEO_COVERAGE_NOTE}",
              "report": "尝试原始报告", "supplement": "补采回执"}
    for field, ref in artifacts.items():
        if ref.get("path"):
            rows.append("<li>" + original(ref["path"], labels.get(field, field), (ref.get("offset_s") or 0) * 1000 if field == "video" else None) +
                        fields([(k, v) for k, v in ref.items() if k not in ("path", "sha256")]) + "</li>")
    rows.append("</ul></details></section>")
    return "".join(rows)


@dataclass(frozen=True)
class Preview:
    step: int
    attempt: int
    image: int
    moment: str
    role: str
    observed_moment: str
    reviewed: bool

    def priority(self):
        same_phase = self.moment in ("after", "result") and self.observed_moment in ("after", "result")
        return (self.moment == self.observed_moment, same_phase, self.reviewed, self.role == "assertion",
                self.step, self.attempt, -self.image)


def concurrent_recordings(obs, recordings):
    """Find recordings on the capture host clock; this does not establish media coverage."""
    identity = obs.get("identity") or {}
    for name, segment in recordings.items():
        binding = segment.get("identity") or {}
        if not all(identity.get(k) and identity[k] == binding.get(k) for k in ("task_id", "sessionId", "device")):
            continue
        video = segment.get("video") or {}
        if not video.get("path") or segment.get("status") not in ("saved", "partial"):
            continue
        try:
            at, start, stop = (datetime.fromisoformat(t) for t in
                               (obs.get("observed_at"), segment.get("started_at"), segment.get("stopped_at")))
            if all(t.tzinfo for t in (at, start, stop)) and start <= at <= stop:
                yield name, video
        except (TypeError, ValueError):
            continue


def case_recordings(case, recordings):
    associated = {}
    concurrent = {}
    for step in case["steps"]:
        for obs in step["attempts"]:
            source = f'步骤 {step["step"]} · {obs["attempt_id"]}'
            ref = (obs.get("artifacts") or {}).get("video") or {}
            if path := ref.get("path"):
                associated.setdefault(path, original(path, f"{source} · 打开关联录像 · {VIDEO_COVERAGE_NOTE} ↗"))
            else:
                for name, segment_video in concurrent_recordings(obs, recordings):
                    path = segment_video["path"]
                    concurrent.setdefault(path, original(path, f"{source} · 打开同期录像段 {name} · {VIDEO_COVERAGE_NOTE} ↗"))
    links = concurrent | associated
    return "".join(f"<p>{link}</p>" for link in links.values())


def case_overview(case, recordings, verdict):
    assessment = case.get("assessment") or {}
    refs = {(str(ref.get("step")), ref.get("attempt_id")) for ref in assessment.get("evidence", [])}
    rows = []
    candidates = []
    attempts = 0
    for i, step in enumerate(case["steps"]):
        observations = step["attempts"]
        attempts += len(observations)
        pictures = []
        for j, obs in enumerate(observations):
            visible = [im for im in obs.get("images", []) if im.get("display_path")]
            for k, image in enumerate(visible):
                pictures.append(Preview(i, j, k, image.get("moment"), image.get("role"), obs.get("moment") or "result",
                                        (str(step["step"]), obs["attempt_id"]) in refs))
        candidates.extend(pictures)
        thumb = overview_picture(max(pictures, key=Preview.priority), case) if pictures else "暂无代表图"
        values = list(dict.fromkeys(string(obs["actual"]) for obs in observations if obs.get("actual") is not None))
        actual = "<br>".join(html(v) for v in values) or ("未取得" if observations else "未执行")
        rows.append(f'<tr><th scope="row">{html(step["step"])}</th><td>{html(step.get("action"))}</td>'
                    f'<td class="expected">{html(step.get("expected"))}</td><td>{actual}</td><td>{thumb}</td><td>'
                    f'<button type="button" class="inspect" data-step="{i}">查看详情（{len(observations)} 次）</button></td></tr>')
    video = case_recordings(case, recordings)
    picture = ""
    if candidates:
        chosen = max(candidates, key=Preview.priority)
        picture = overview_picture(chosen, case)
    return (f'<section class="conclusion"><div><p class="eyebrow">执行结论 · {html(verdict)}</p>'
            f'<h3>{html(case.get("title") or case["case_id"])}</h3>'
            f'<p>{html(assessment.get("reason") or case.get("reason") or "可逐步查看本次采集记录。")}</p>{video}</div>{picture}</section>'
            f'<section class="matrix"><h3>证据矩阵</h3><p>{len(rows)} 个步骤 · {attempts} 次采集</p>'
            '<div class="table-scroll"><table><thead><tr><th>步骤</th><th>操作</th><th>预期</th><th>现场读值</th>'
            '<th>完整缩略图</th><th>采集明细</th></tr></thead><tbody>' + "".join(rows) + '</tbody></table></div></section>')


def overview_picture(selection, case):
    step = case["steps"][selection.step]
    obs = step["attempts"][selection.attempt]
    moment = MOMENT.get(selection.moment, selection.moment or "时点未记录")
    label = f'步骤 {step["step"]} · {obs["attempt_id"]} · {ROLE.get(selection.role, "待核图")} · {moment}'
    source = f"{selection.step},{selection.attempt},{selection.image}"
    return (f'<figure><button type="button" class="zoom preview" data-source="{source}" '
            f'aria-label="放大{html(label)}"><img loading="lazy" decoding="async" alt="{html(label)}"></button>'
            f'<figcaption>{html(label)}</figcaption></figure>')


def render(index, directory):
    content = []
    case_links = []
    title = f'{index["module"]} · Android 探索与回放报告'
    meta = fields([("任务编号", index["task_id"]), ("任务状态", STATUS.get(index.get("status"), index.get("status"))),
                   ("产品目录", index["product_dir"]), ("用例来源", index.get("source")),
                   ("执行环境", index.get("environment")), ("最后执行位置", index.get("last_position")),
                   ("收尾原因", index.get("reason"))])
    for segment_id, segment in (index.get("recordings") or {}).items():
        video = segment.get("video", {})
        meta += fields([("录屏段", segment_id), ("开始", segment.get("started_at")),
                        ("结束", segment.get("stopped_at")), ("录屏状态", segment.get("status")),
                        ("原片首帧 PTS（秒）", video.get("coverage_start_s")), ("原片末帧 PTS（秒）", video.get("coverage_end_s")),
                        ("主机起止间隔（秒）", segment.get("host_elapsed_s")), ("解码首末帧间隔（秒）", segment.get("media_duration_s")),
                        ("任务墙钟覆盖", segment.get("wall_clock_coverage")),
                        ("录屏缺项", segment.get("reason")), ("原件缺项", segment.get("evidence_gaps"))])
        meta += original(video.get("path"), "本段录像")
    for position, case in enumerate(index["cases"], 1):
        label = f'{case["case_id"]} · {case.get("title") or case["case_id"]}'
        heading = " · ".join(str(v) for v in (case["case_id"], case.get("version")) if v)
        status = (case.get("assessment") or {}).get("status")
        verdict = STATUS.get(status, status) or case.get("conclusion") or "待复核"
        anchor = f"case-{position}"
        case_links.append(f'<a href="#{anchor}"><b>{html(case["case_id"])}</b>'
                          f'<span>{html(case.get("title") or case["case_id"])}</span></a>')
        content.append(f'<section id="{anchor}" class="case" tabindex="-1" data-label="{html(label)}" '
                       f'data-version="{html(case.get("version") or "")}" data-verdict="{html(verdict)}">'
                       f'<div class="case-heading"><h2>{html(heading)}</h2><a href="#directory">返回用例目录 ↑</a></div>')
        content.append(case_overview(case, index.get("recordings") or {}, verdict))
        content.append("<details><summary>用例版本、前置条件与复核记录</summary>" + fields([("版本", case.get("version")), ("前置条件", case.get("preconditions")),
                               ("用例结论", case.get("conclusion")), ("停留位置及原因", case.get("reason"))]))
        if assessment := case.get("assessment"):
            content.append("<h3>用例证据复核</h3>" + fields([
                ("复核结论", STATUS.get(assessment.get("status"), assessment.get("status"))),
                ("复核依据", assessment.get("reason")), ("关联步骤及尝试", assessment.get("evidence"))]))
        content.append("</details>")
        content.append('<details class="readings"><summary>步骤与采集明细</summary>'
                       '<nav class="detail-nav" aria-label="本例步骤明细"><label>步骤<select class="step-choice"></select>'
                       '</label><label>尝试<select class="attempt-choice"></select></label></nav>')
        for step in case["steps"]:
            label = f'{step["step"]} · {string(step.get("action"))}'
            content.append(f'<article class="step" data-label="{html(label)}"><h3>步骤 {html(step["step"])}</h3>')
            content.append(fields([("操作", step.get("action")), ("业务预期", step.get("expected"))]))
            for obs in step["attempts"]:
                content.append(show_attempt(obs, directory))
            if not step["attempts"]:
                content.append("<p>未执行 · 没有本步骤的当次读值或现场原件。</p>")
            content.append("</article>")
        content.append("</details></section>")
    template = Path(__file__).with_name("module_report_view.html").read_text(encoding="utf-8")
    sections = {"TITLE":html(title), "META":meta, "DIRECTORY":"".join(case_links), "CONTENT":"".join(content)}
    return re.sub(r"@@(TITLE|META|DIRECTORY|CONTENT)@@", lambda match: sections[match[1]], template)


def export(request):
    if request.keys() != {"action", "archive_html", "output"}:
        raise ValueError("单文件导出需要归档报告和新的 HTML 输出路径")
    source = Path(request["archive_html"]).resolve(strict=True)
    target = Path(request["output"]).resolve()
    if source == target or target.suffix.lower() != ".html":
        raise ValueError("请为单文件导出指定独立 HTML 文件")
    doc = source.read_text(encoding="utf-8")
    if FORMAT not in doc or source.parent.parent.name != "report":
        raise ValueError("请选择 app-report 生成的模块归档报告")

    def embed(match):
        path = source.parent / match[1]
        if path.resolve() != path:
            raise ValueError("代表图路径已重定向")
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != match[2]:
            raise ValueError("归档代表图已变化")
        mime = "jpeg" if match[3] == "jpg" else match[3]
        return f'src="data:image/{mime};base64,{base64.b64encode(raw).decode("ascii")}"'

    doc = ASSET.sub(embed, doc)
    doc = re.sub(r'<a class="original" href="[^"]+">([^<]*)</a>', r'<span>\1（归档原件）</span>', doc)
    report_entry.publish(target, doc.encode("utf-8"))
    return dict(html=str(target), archive_html=str(source))


def run(request):
    if request.get("action") == "export":
        return export(request)
    if request.get("action", "rebuild") != "rebuild":
        raise ValueError("请选择 rebuild 或 export")
    allowed = {"root", "task_id", "product_dir", "module", "action", "attempts", "kind", "attempt", "review_id", "version"}
    if request.keys() - allowed:
        raise ValueError("模块归档仅接受任务或尝试身份及归属")
    root = Path(request["root"]).resolve(strict=True)
    refs = request.get("attempts")
    if "kind" in request:
        refs = [{k:request[k] for k in ("kind", "attempt", "review_id", "version")}]
    task_id = request.get("task_id")
    if refs is not None:
        if not isinstance(refs, list) or not refs:
            raise ValueError("请提供本任务已有的尝试")
        task_id = task_id or (refs[0]["attempt"] if len(refs) == 1 else None)
        metadata = request
    else:
        from .exploration_task import task_folder
        manifest = task_folder(root, task_id) / "task.json"
        if manifest.resolve() != manifest:
            raise ValueError("任务清单路径已重定向")
        metadata = json.loads(manifest.read_bytes())
        for key in ("product_dir", "module"):
            if key in request and request[key] != metadata.get(key):
                raise ValueError("请求的归属与原任务不一致")
    name = safe_component(task_id)
    directory = archive_directory(metadata)
    directory.mkdir(parents=True, exist_ok=True)
    lock = directory / ".app-report.lock"
    if lock.resolve() != lock:
        raise ValueError("归档锁路径已重定向")
    with closing(sqlite3.connect(lock, timeout=60)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        if refs is None:
            index = task_evidence.run(dict(root=str(root), task_id=name))
        else:
            index = dict(task_id=name, product_dir=metadata.get("product_dir"), module=metadata.get("module"),
                         status="completed", cases=[])
            merge_attempts(index, root, refs, True)
            task_evidence.finalize(index)
        if archive_directory(index) != directory:
            raise ValueError("任务归属在归档期间变化，请重新核实")
        return publish_module(root, name, index, directory, refs)


def publish_module(root, name, index, directory, refs):
    root_id = hashlib.sha256(str(root).encode("utf-8")).hexdigest()[:12]
    target = directory / f"{name}-{root_id}.html"
    if target.resolve() != target:
        raise ValueError("归档 HTML 路径已重定向")
    sources = sorted((r["kind"], r["attempt"], r["review_id"], r["version"]) for r in refs) if refs else "task"
    owner = hashlib.sha256(json.dumps([str(root), name, index["module"], sources],
                                     ensure_ascii=False).encode("utf-8")).hexdigest()
    marker = f'<meta name="app-report-owner" content="{owner}">'
    body = render(index, directory).replace(FORMAT, FORMAT + marker, 1).encode("utf-8")
    if target.exists():
        old = target.read_bytes()
        if old != body:
            if marker.encode() not in old or FORMAT.encode() not in old:
                raise ValueError("归档位置已有不同来源的文件")
            with NamedTemporaryFile(dir=directory, delete=False) as tmp:
                staging = Path(tmp.name)
            try:
                staging.write_bytes(body)
                staging.replace(target)
            finally:
                staging.unlink(missing_ok=True)
    else:
        report_entry.publish(target, body)
    return dict(html=str(target), task_id=name, module=index["module"], cases=len(index["cases"]))
