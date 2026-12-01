"""Resolve a released APP branch without reading the author's draft database."""
import hashlib
import json
from pathlib import Path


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
    for key in ("review_id", "version", "pilot_sha256"):
        if handoff[key] != manifest[key]:
            raise ValueError("所选用例、版本或试点与发布清单不符")
    if (manifest["schema"] != "app-uitest.release.v1" or manifest["state"] != "active"
            or digest(root / "pilot.json") != manifest["pilot_sha256"]):
        raise ValueError("试点绑定或发布状态已变化")
    for name in ASSETS:
        path = branch / name
        if path.resolve() != path or digest(path) != manifest["files"].get(name):
            raise ValueError(f"已发布文件缺失、被替换或摘要不符：{name}")
    source = json.loads((branch / ASSETS[0]).read_text(encoding="utf-8"))
    data = json.loads((branch / ASSETS[1]).read_text(encoding="utf-8"))
    case = handoff["case"]
    if (source["schema_version"] != "ui-test.source-case.v2" or source["case_id"] != handoff["review_id"]
            or source["case_version"] != handoff["version"] or source["title"] != case["title"]
            or len(source["steps"]) != len(case["steps"])):
        raise ValueError("发布源用例与所选版本不一致")
    for authored, released in zip(case["steps"], source["steps"]):
        if (authored["action"] != released["intent"] or authored["expected"] != released["expected_result"]
                or authored["source"] not in released["evidence"]):
            raise ValueError("业务步骤、预期或来源与发布源用例不符")
    if manifest.get("case_sha256") != case_digest(case):
        raise ValueError("已评审业务内容与发布清单不符")
    return dict(handoff=handoff, manifest=manifest, branch=str(branch), source=source, data=data)


def case_digest(case):
    payload = json.dumps(case, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()
