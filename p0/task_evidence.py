"""Rebuild the evidence of a module task from its manifest and original files."""
from contextlib import closing
from copy import deepcopy
from datetime import datetime
import hashlib
import json
import math
from pathlib import Path
import re
import sqlite3
import xml.etree.ElementTree as ET

from .explore import IDENTITY, READABLE, locate


class Originals:
    def __init__(self, folder):
        self.folder = Path(folder).resolve(strict=True)
        self.digests = {}

    def check(self, ref, extensions=()):
        name = ref.get("path")
        if not isinstance(name, str) or not name:
            return None, "未登记原件路径"
        relative = Path(name)
        if relative.anchor or ".." in relative.parts or ":" in name or "\x00" in name:
            return None, "原件不属于本任务目录"
        path = self.folder / relative
        try:
            if path.resolve() != path or not path.is_file():
                return None, "本任务原件缺失或路径已改变"
            if extensions and path.suffix.lower() not in extensions:
                return None, "原件类型与登记用途不符"
            if path not in self.digests:
                with path.open("rb") as original:
                    self.digests[path] = hashlib.file_digest(original, "sha256").hexdigest()
            if self.digests[path] != ref.get("sha256"):
                return None, "原件摘要缺失或与采集记录不符"
        except (OSError, RuntimeError, ValueError) as exc:
            return None, f"原件无法读取（{exc}）"
        return str(path), None

    def image(self, candidate):
        original, error = self.check(candidate, (".jpg", ".jpeg", ".png", ".webp"))
        return dict(candidate, original=original, validation_error=error)


def classify(candidate, representatives):
    original = candidate["original"]
    error = candidate.get("validation_error")
    role = candidate.get("role")
    moment = candidate.get("moment")
    relevance = candidate.get("relevance")
    display = None
    decision = "review"
    if error:
        reason = error
    elif relevance == "irrelevant" and candidate.get("reason"):
        decision, reason = "exclude", candidate["reason"]
    elif relevance in ("uncertain", "irrelevant") or role not in ("assertion", "context") or not moment:
        reason = candidate.get("reason") or "尚缺与步骤、观察时点或断言的明确关联"
    elif relevance in (None, "relevant"):
        digest = candidate["sha256"]
        if digest in representatives:
            decision, reason = "duplicate", "内容摘要完全相同，保留本次出现及原件引用"
        else:
            decision = "keep"
            reason = candidate.get("reason") or ("展示断言对象" if role == "assertion" else "展示步骤上下文")
        display = representatives.setdefault(digest, original)
    else:
        reason = "无法识别图片相关性"
    return dict(candidate, original=original, display_path=display, decision=decision, classification_reason=candidate.get("reason"),
                reason=reason, role=role or "context", moment=moment)


def valid_selector(selector):
    return (isinstance(selector, dict) and bool(selector) and not selector.keys() - IDENTITY
            and all(isinstance(value, str) and value for value in selector.values()))


def verdict(step, observation, package):
    expected = step.get("expected")
    if expected is None or expected == "":
        return "observed", "探索目标未设业务预期，保留本次观察"
    state = observation.get("action_state")
    if state not in ("sent", "observed", "outcome-observed"):
        return "pending", "操作送达或执行状态尚未确认"
    receipt = observation["artifacts"].get("receipt")
    if receipt or state == "sent":
        try:
            raw = json.loads(Path((receipt or {})["path"]).read_bytes())
            if (not isinstance(raw, dict) or raw.get("isError")
                    or (raw.get("structuredContent") is None and not raw.get("content"))):
                raise ValueError
        except (KeyError, OSError, ValueError, TypeError):
            return "pending", "动作回执失败、缺失或无法核验"
    kind = step.get("assertion_kind")
    if kind == "transition":
        video = observation["artifacts"].get("video", {})
        reason = ("过程录像等待复核对应转场区间" if video.get("path") else "缺少覆盖转场的过程画面")
        return "pending", reason
    if kind not in (None, "", "control"):
        return "pending", "需对照该业务预期复核现场证据"
    read = observation.get("read") or {}
    target, attr, scope = read.get("selector"), read.get("attribute"), read.get("scope")
    if (not package or not valid_selector(target) or attr not in READABLE or attr in target
            or (scope is not None and not valid_selector(scope))):
        return "pending", "缺少可独立读取的唯一控件或属性"
    reference = step.get("expected_value")
    if reference is None:
        reference = expected
    if (not isinstance(reference, str) or read.get("expected", reference) != reference
            or (step.get("expected_value") is not None and "expected" not in read)):
        return "pending", "控件读值与完整业务预期的对应关系待核"
    row = observation["artifacts"].get("evidence", {})
    if not row.get("path") or row["path"] == observation["artifacts"].get("before", {}).get("path"):
        return "pending", "缺少该次操作后的独立控件树"
    try:
        node = locate(Path(row["path"]).read_bytes(), target, package, scope)
        if attr not in node or node.get("password") == "true":
            return "pending", "控件缺少可复核的属性"
        if node[attr] != observation.get("actual"):
            return "pending", "本次记录读值与独立控件树不一致"
        if node[attr] == reference:
            return "passed", "唯一控件的独立读值与预期相符"
        return "failed", "唯一控件的独立读值与预期不符"
    except (OSError, ET.ParseError, ValueError) as exc:
        return "pending", f"控件树无法独立复核（{exc}）"


def build_index(manifest, folder):
    """Return a derived view. Original manifests, images and retries stay intact."""
    index = deepcopy(manifest)
    originals = Originals(folder)
    package = (index.get("environment") or {}).get("package")
    for case in index["cases"]:
        for step in case["steps"]:
            for observation in step.get("attempts", []):
                gaps = list(observation.get("evidence_gaps") or [])
                artifacts = {}
                for field, ref in (observation.get("artifacts") or {}).items():
                    suffixes = (".xml",) if field in ("evidence", "before") else ()
                    path, error = originals.check(ref, suffixes)
                    artifacts[field] = dict(ref, path=path)
                    if error:
                        gaps.append(f"{field}：{error}")
                images = [originals.image(image) for image in observation.get("images", [])]
                observation.update(artifacts=artifacts, images=images, expected=step.get("expected"),
                                   evidence_gaps=list(dict.fromkeys(gaps)))
                status, reason = verdict(step, observation, package)
                observation.update(business_status=status, business_reason=reason)
    for segment in (index.get("recordings") or {}).values():
        for field in ("start_receipt", "stop_receipt", "video"):
            if not segment.get(field) and segment.get("status") in ("saved", "partial"):
                segment.setdefault("evidence_gaps", []).append(f"{field}：未登记已完成录屏的原件")
                segment["status"] = "gap"
            if ref := segment.get(field):
                path, error = originals.check(ref, (".mp4",) if field == "video" else (".json",))
                segment[field] = dict(ref, path=path)
                if error:
                    segment.setdefault("evidence_gaps", []).append(f"{field}：{error}")
                    segment["status"] = "gap"
                    if field == "video":
                        segment[field].pop("coverage_start_s", None)
                        segment[field].pop("coverage_end_s", None)
        describe_coverage(segment)
    if index.get("legacy_attempts"):
        from .legacy_evidence import merge_attempts
        merge_attempts(index, Path(folder).parent.parent, index["legacy_attempts"], False)
    finalize(index, load_reviews(folder))
    return index


def load_reviews(folder):
    path = Path(folder) / "image-reviews.sqlite"
    if path.resolve() != path:
        raise ValueError("图片分类记录路径已重定向")
    if not path.exists():
        return {}
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        if not db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='image_reviews'").fetchone():
            return {}
        return {key: json.loads(value) for key, value in db.execute("SELECT occurrence, review FROM image_reviews")}


def occurrence(case, step, obs, position, image):
    return json.dumps([case["case_id"], case.get("version"), str(step["step"]), obs.get("attempt_id"),
                       position, image.get("sha256")], ensure_ascii=False)


def describe_coverage(segment):
    # An Appium stop receipt may return just the last portion of a long or interrupted recording.
    # Decodable media PTS alone cannot establish that portion's origin on the task clock.
    segment["wall_clock_coverage"] = "未知：原片尚未与任务时点对齐"
    video = segment.get("video") or {}
    try:
        start = datetime.fromisoformat(segment["started_at"])
        stop = datetime.fromisoformat(segment["stopped_at"])
        if start.tzinfo is None or stop.tzinfo is None:
            return
        wall = (stop - start).total_seconds()
        media = video["coverage_end_s"] - video["coverage_start_s"]
        if wall <= 0 or not math.isfinite(media) or media <= 0:
            return
        segment.update(host_elapsed_s=wall, media_duration_s=media)
        if (segment.get("status") == "saved" and wall <= 30
                and abs(wall - media) <= min(2.0, max(0.25, wall * 0.10))):
            segment["short_clock_estimate"] = True
            segment["wall_clock_coverage"] = "短片起止回执与可解码时长相近，仅可估算"
        else:
            segment["wall_clock_coverage"] = "未知：仅能核对原片 PTS；长片、截段或时长不一致需逐画面对时"
    except (KeyError, TypeError, ValueError):
        return


def link_video(index, obs):
    artifacts = obs.setdefault("artifacts", {})
    explicit = artifacts.get("video")
    if explicit and explicit.get("path"):
        # A requested original-media offset is independent of the capture host clock.
        for segment in (index.get("recordings") or {}).values():
            video = segment.get("video") or {}
            binding = segment.get("identity") or {}
            identity = obs.get("identity") or {}
            if (segment.get("status") in ("saved", "partial") and video.get("path") == explicit["path"]
                    and video.get("sha256") == explicit.get("sha256")
                    and all(identity.get(k) and identity[k] == binding.get(k) for k in ("task_id","device","sessionId"))):
                return
        artifacts.pop("video")
        obs["evidence_gaps"].append("录像缺项：指定录像与可核验的本次录屏段不符")
    identity = obs.get("identity") or obs
    for segment in (index.get("recordings") or {}).values():
        binding = segment.get("identity") or {}
        if (not all(identity.get(k) and identity[k] == binding.get(k) for k in ("task_id", "sessionId", "device"))
                or not segment.get("short_clock_estimate")):
            continue
        video = segment.get("video") or {}
        try:
            start = datetime.fromisoformat(segment["started_at"])
            stop = datetime.fromisoformat(segment["stopped_at"])
            at = datetime.fromisoformat(obs["observed_at"])
            if any(t.tzinfo is None for t in (at, start, stop)):
                continue
            offset = video["coverage_start_s"] + (at - start).total_seconds()
            if (start <= at <= stop and video.get("path")
                    and video["coverage_start_s"] <= offset <= video["coverage_end_s"]):
                artifacts["video"] = dict(video, offset_s=offset, offset_basis="主机时钟估算，未核实对应帧",
                                          segment_id=binding.get("attempt_id"), coverage_note=segment.get("reason"))
                return
        except (KeyError, TypeError, ValueError):
            continue
    detail = "没有已登记的录像段" if not index.get("recordings") else "没有可核对同任务、会话、设备及本步时点的原片区间"
    obs.setdefault("evidence_gaps", []).append("录像缺项：" + detail)


def finalize(index, reviews=None):
    representatives = {}
    contexts = {"before", "start", "pre_submit"}
    for case in index["cases"]:
        for step in case["steps"]:
            rows = step.get("attempts", [])
            for obs in rows:
                gaps = obs.setdefault("evidence_gaps", [])
                images = []
                for pos, candidate in enumerate(obs.get("images", []), 1):
                    key = occurrence(case, step, obs, pos, candidate)
                    image = classify({**candidate, **(reviews or {}).get(key, {})}, representatives)
                    image["image_index"] = pos
                    images.append(image)
                    if not image.get("original"):
                        gaps.append(image["reason"])
                obs["images"] = images
                moment = obs.get("moment") or "result"
                if not any(i["display_path"] and (i["moment"] == moment or
                           (moment not in contexts and i["moment"] not in contexts)) for i in images):
                    if not any("截图缺失" in str(g) for g in gaps):
                        gaps.append("截图缺失：本次尝试没有可对应该观察时点的代表图")
                link_video(index, obs)
                obs["evidence_gaps"] = list(dict.fromkeys(gaps))
            for child in rows:
                gap = child.get("source_gap")
                parent_id = gap.get("attempt_id") if isinstance(gap, dict) else child.get("source_attempt")
                if parent_id:
                    parent = next((r for r in rows if r.get("attempt_id") == parent_id), None)
                    if parent is not None:
                        captured = any(i["original"] for i in child["images"])
                        parent.setdefault("supplements", []).append(dict(attempt_id=child["attempt_id"],
                            observed_at=child.get("observed_at"), status="已补采" if captured else "截图缺失",
                            reason=[g for g in child.get("evidence_gaps", []) if "截图" in g]))


def review_image(request, index, folder):
    entries = [obs for case in index["cases"] if case["case_id"] == request.get("case_id")
               for step in case["steps"] if str(step["step"]) == str(request.get("step"))
               for obs in step.get("attempts", []) if obs.get("attempt_id") == request.get("attempt_id")]
    n = request.get("image_index")
    if len(entries) != 1 or type(n) != int or not 1 <= n <= len(entries[0]["images"]):
        raise ValueError("请选择本任务步骤、尝试及从 1 开始的候选图位置")
    image = entries[0]["images"][n - 1]
    if not image.get("original") or image["sha256"] != request.get("sha256"):
        raise ValueError("候选图原件或摘要与所选出现位置不符")
    review = {k: request.get(k) for k in ("role", "relevance", "reason")}
    if (review["role"] not in ("assertion", "context") or review["relevance"] not in ("relevant", "irrelevant", "uncertain")
            or not isinstance(review["reason"], str) or not review["reason"].strip()):
        raise ValueError("请提供图片用途、相关性和本次分类理由")
    path = folder / "image-reviews.sqlite"
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("CREATE TABLE IF NOT EXISTS image_reviews (occurrence TEXT PRIMARY KEY, review TEXT NOT NULL)")
        case = next(c for c in index["cases"] if c["case_id"] == request["case_id"])
        key = occurrence(case, request, entries[0], n, image)
        db.execute("INSERT OR REPLACE INTO image_reviews VALUES (?, ?)", (key, json.dumps(review, ensure_ascii=False)))


def run(request):
    task_id = request["task_id"]
    if not isinstance(task_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", task_id):
        raise ValueError("请选择本试点已有的任务编号")
    root = Path(request["root"]).resolve(strict=True)
    path = root / "tasks" / task_id / "task.json"
    if path.resolve() != path or not path.is_file():
        raise ValueError("缺少本任务的采集清单")
    manifest = json.loads(path.read_text(encoding="utf-8-sig"))
    if manifest.get("task_id") != task_id:
        raise ValueError("任务编号与清单不符")
    index = build_index(manifest, path.parent)
    if request.get("action") == "classify_image":
        review_image(request, index, path.parent)
        index = build_index(manifest, path.parent)
    elif request.get("action") not in (None, "index"):
        raise ValueError("请选择 index 或 classify_image")
    if "step" in request and "case_id" not in request:
        raise ValueError("查询单步时请选择用例或目标编号")
    if "case_id" in request:
        index["cases"] = [case for case in index["cases"] if case["case_id"] == request["case_id"]]
        if len(index["cases"]) != 1:
            raise ValueError("查不到唯一的用例或目标")
        case = index["cases"][0]
        if "step" in request:
            case["steps"] = [step for step in case["steps"] if str(step["step"]) == str(request["step"])]
            if len(case["steps"]) != 1:
                raise ValueError("查不到唯一的用例步骤")
    return index
