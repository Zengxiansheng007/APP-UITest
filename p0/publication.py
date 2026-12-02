"""Resolve a released APP branch without reading the author's draft database."""
from contextlib import closing, contextmanager
import sqlite3
import hashlib
import json
from pathlib import Path

from .case_projection import project


ASSETS = ("source/source-case.v2.json", "tests/test-data.json", "human/human-view.md")


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read_active(root):
    root = Path(root).resolve(strict=True)
    handoff = json.loads((root / "handoff.json").read_text(encoding="utf-8"))
    binding = handoff.get("publication")
    if not isinstance(binding, dict):
        raise ValueError("既有交接缺少有效发布清单，仅可查阅历史")
    branch = Path(binding["branch"]).resolve(strict=True)
    manifest_path = branch / "release.json"
    if digest(manifest_path) != binding["manifest_sha256"]:
        raise ValueError("当前生效清单已被替换或损坏")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if "handoff_sha256" in manifest:
        reviewed = {k: v for k, v in handoff.items() if k != "publication"}
        if case_digest(reviewed) != manifest["handoff_sha256"]:
            raise ValueError("候选对照、裁决或评审回执与已发布清单不符")
    for key in ("review_id", "version", "pilot_sha256"):
        if handoff[key] != manifest[key]:
            raise ValueError("所选用例、版本或试点与发布清单不符")
    if (manifest["schema"] != "app-uitest.release.v1" or manifest["state"] != "active"
            or type(manifest["version"]) is not int
            or digest(root / "pilot.json") != manifest["pilot_sha256"]):
        raise ValueError("试点绑定或发布状态已变化")
    for name in ASSETS:
        path = branch / name
        if path.resolve() != path or digest(path) != manifest["files"].get(name):
            raise ValueError(f"已发布文件缺失、被替换或摘要不符：{name}")
    source = json.loads((branch / ASSETS[0]).read_text(encoding="utf-8"))
    data = json.loads((branch / ASSETS[1]).read_text(encoding="utf-8"))
    case = handoff["case"]
    if manifest.get("case_sha256") != case_digest(case):
        raise ValueError("已评审业务内容与发布清单不符")
    expected_source, expected_data, expected_human = project(
        case, handoff["review_id"], handoff["version"], manifest.get("branch_id"))
    human = (branch / ASSETS[2]).read_text(encoding="utf-8")
    if (case_digest(source) != case_digest(expected_source) or case_digest(data) != case_digest(expected_data)
            or human not in (expected_human, expected_human + "\n")):
        raise ValueError("发布源用例、分支数据或四列全文与所选版本不一致")
    return dict(handoff=handoff, manifest=manifest, branch=str(branch), source=source, data=data)


def selected(request):
    release = read_active(request["root"])
    packet = release["handoff"]
    if (type(request["version"]) is not int or request["version"] != packet["version"]
            or request["review_id"] != packet["review_id"]):
        raise ValueError("所选用例或版本与生效发布不符")
    return release


def case_digest(case):
    payload = json.dumps(case, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


@contextmanager
def publication_lock(root):
    """Serialize branch changes and script creation independently of author drafts."""
    with closing(sqlite3.connect(Path(root) / "publication-lock.sqlite3", timeout=30)) as db:
        with db:
            db.execute("BEGIN IMMEDIATE")
            yield
