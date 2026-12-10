"""Read-only index of the originals declared by one Android exploration or replay."""
import argparse
import hashlib
from collections import defaultdict
import json
from pathlib import Path
import re
from .step_originals import IMAGE_FIELDS, describe_controls, image_name
from .gap_recapture import describe_gap

COLLECTIONS = {"replay": "replays", "exploration": "explorations"}


def artifact(folder, name, extensions):
    """Return a direct, regular file of the declared type inside this attempt."""
    if not isinstance(name, str) or not name or name in (".", "..") or re.search(r"[\\/:\x00]", name):
        return None
    path = folder / name
    if path.suffix.lower() not in extensions or path.resolve() != path or not path.is_file():
        return None
    return str(path)


def run(request: dict) -> dict:
    if "task_id" in request:
        from .task_evidence import run as task_index
        return task_index(request)
    root = Path(request["root"]).resolve(strict=True)
    kind, attempt = request["kind"], request["attempt"]
    if kind not in COLLECTIONS or not isinstance(attempt, str) or not re.fullmatch(r"[a-zA-Z0-9_-]+", attempt):
        raise ValueError("请选择既有探索或回放及其尝试编号")
    folder = root / COLLECTIONS[kind] / attempt
    report = folder / "report.json"
    if report.resolve() != report or not report.is_file():
        raise ValueError("本次尝试缺少独立的 report.json")
    data = json.loads(report.read_text(encoding="utf-8"))
    review = data["review"] if kind == "exploration" else data
    case_id = review.get("id" if kind == "exploration" else "review_id")
    version = review.get("version")
    if (not case_id or request["review_id"] != case_id or type(request["version"]) is not int
            or version != request["version"]):
        raise ValueError("用例与版本不属于所选尝试")
    planned = review["case"]["steps"]
    wanted = request.get("step")
    if wanted is not None and (type(wanted) is not int or not 1 <= wanted <= len(planned)):
        raise ValueError("步骤序号超出本次用例范围")
    requested_reading = request.get("reading")
    if requested_reading is not None and (wanted is None or type(requested_reading) is not int):
        raise ValueError("历史读数须指定步骤和从 1 开始的序号")
    records = {}
    sources = {}
    owners = defaultdict(set)
    for position, step in enumerate(data["steps"]):
        index = step["index"]
        if type(index) is not int or not 1 <= index <= len(planned) or index in records:
            raise ValueError("报告中步骤身份不明确")
        records[index] = step
        sources[index] = f"{report}#/steps/{position}/result"
        # Reject references claimed by different steps, including earlier read attempts.
        for reading in [step, *step.get("attempts", [])]:
            for key in ("before", "evidence", "before_screenshot", "screenshot"):
                name = (reading.get("result") or {}).get(key)
                if isinstance(name, str):
                    owners[Path(name)].add(index)
    entries = []
    for index, reviewed in enumerate(planned, start=1):
        if wanted is not None and wanted != index:
            continue
        record = records.get(index, {})
        history = record.get("attempts", [])
        if requested_reading is not None:
            if not 1 <= requested_reading <= len(history):
                raise ValueError("历史读数不属于本步骤")
            record = history[requested_reading - 1]
            sources[index] = sources[index].removesuffix("/result") + f"/attempts/{requested_reading - 1}/result"
        result = record.get("result") or {}
        plan = record.get("plan", {})
        artifacts = {}
        hashes = {}
        changed = []
        missing = []
        if not result:
            missing.append("result")
        for key in ("before", "evidence", "before_screenshot", "screenshot"):
            is_image = key in IMAGE_FIELDS.values()
            extensions = (".png", ".jpg", ".jpeg") if is_image else (".xml",)
            name = result.get(key)
            artifacts[key] = artifact(folder, name, extensions)
            if artifacts[key] and len(owners[Path(name)]) > 1:
                field = "before" if key == "before_screenshot" else "evidence"
                sealed = result.get("artifact_sha256") or {}
                if not (kind == "exploration" and is_image and artifacts.get(field) and
                        name == image_name(hashes[field], sealed.get(key))):
                    artifacts[key] = None
            if artifacts[key]:
                with open(artifacts[key], "rb") as original:
                    hashes[key] = hashlib.file_digest(original, "sha256").hexdigest()
                sealed = result.get("artifact_sha256")
                if sealed is not None and sealed.get(key) != hashes[key]:
                    changed.append(key)
                    artifacts[key] = None
            if artifacts[key] is None and (not is_image or key in result):
                missing.append(key)
        if result.get("actual") is None:
            missing.append("actual")
        entries.append(dict(index=index, reviewed=reviewed, plan=plan, result=result,
                            expected=plan.get("expected"), actual=result.get("actual"),
                            artifacts=artifacts, sha256=hashes, changed=changed,
                            missing=missing, source=sources.get(index), historical_count=len(history)))
        if kind == "exploration":
            describe_controls(entries[-1], (data.get("pilot") or {}).get("package"))
            describe_gap(entries[-1], root, attempt, case_id, version, data)
    start = data.get("start") or {}
    start_image = artifact(folder, start.get("screenshot"), (".png",))
    if start_image and "screenshot_sha256" in start:
        if hashlib.sha256(Path(start_image).read_bytes()).hexdigest() != start["screenshot_sha256"]:
            start_image = None
    return dict(kind=kind, attempt=attempt, review_id=case_id, version=version, pilot=data.get("pilot"),
                evidence_kind=data.get("evidence_kind"),
                package=(data.get("pilot") or {}).get("package"), report=str(report), steps=entries,
                start_screenshot=start_image)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("request", type=Path)
    args = parser.parse_args()
    try:
        index = run(json.loads(args.request.read_text(encoding="utf-8-sig")))
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.exit(2, f"{exc}\n")
    print(json.dumps(index, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
