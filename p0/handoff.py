"""Compare independent recordings and publish a single reviewed P0 per pilot."""
import hashlib
import json
import os
from itertools import zip_longest
from pathlib import Path
from tempfile import NamedTemporaryFile

from .computer import candidate_file, read, write
from .review import ReviewStore, questions

MODES = ("computer", "finger")
FIELDS = ("action", "input", "expected")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def _candidate(root, folder, mode, binding, path=None):
    folder = (root / folder).resolve()
    if folder.parent != (root / "recordings").resolve() or not folder.name.startswith(mode + "-"):
        raise ValueError("请选择本试点对应入口的录制目录")
    path = path or candidate_file(folder)
    raw = path.read_bytes()
    item = json.loads(raw)
    manifest = folder / ("computer.json" if mode == "computer" else "recording.json")
    manifest_bytes = manifest.read_bytes()
    meta = json.loads(manifest_bytes)
    evidence = {manifest.relative_to(root).as_posix(): digest(manifest_bytes)}
    if item["mode"] != mode or binding != item["pilot_sha256"] or binding != meta["pilot_sha256"]:
        raise ValueError("候选录制与当前试点绑定不一致")
    if item["case"]["source"] != manifest.relative_to(root).as_posix():
        raise ValueError("候选用例指向了其他录制")
    steps = item["steps"]
    if not steps or len(steps) != len(item["case"]["steps"]):
        raise ValueError("候选步骤不完整，请重新转写")
    if mode == "computer" and (not meta["stopped"] or meta["event_count"] != len(steps)):
        raise ValueError("电脑录制未完整转写")
    if mode == "finger" and meta["state"] == "recording":
        raise ValueError("请结束手机录制后重新转写")
    for index, (step, case_step) in enumerate(zip(steps, item["case"]["steps"]), 1):
        if any(step[k] != case_step[k] for k in ("action", "expected", "source")):
            raise ValueError("候选用例与转写不一致，请重新转写")
        refs = case_step["data_refs"]
        if [item["case"]["data"][key] for key in refs] != ([step["input"]] if step["input"] else []):
            raise ValueError("候选输入与用例数据不一致")
        traces = []
        missing = False
        if mode == "computer":
            event = folder / f"event-{index:04d}.json"
            if step["source"] != event.relative_to(root).as_posix():
                raise ValueError("步骤来源与电脑录制事件不一致")
            if event.is_file():
                event_bytes = event.read_bytes()
                details = json.loads(event_bytes)
                evidence[event.relative_to(root).as_posix()] = digest(event_bytes)
                traces.append(event)
                missing = details["status"] != "sent"
                for phase in ("before", "after"):
                    frame = folder / f"{event.stem}-{phase}.png"
                    if details.get(phase) != frame.name or not frame.is_file():
                        missing = True
                    else:
                        traces.append(frame)
            else:
                missing = True
        else:
            timeline = {frame["file"]: frame["elapsed_ms"] for frame in meta["frames"]}
            locations = []
            for name in step["frames"]:
                frame = folder / name
                if frame.resolve().parent != folder or name not in timeline or frame.suffix != ".png":
                    raise ValueError("步骤来源与手指录制画面不一致")
                locations.append(f"{frame.relative_to(root).as_posix()} @ {timeline[name]}ms")
                if frame.is_file():
                    traces.append(frame)
                else:
                    missing = True
            if step["source"] != "、".join(locations):
                raise ValueError("步骤来源与手指录制时间不一致")
            missing = missing or step["gap"]
        step["traces"] = [p.relative_to(root).as_posix() for p in traces]
        for relative in step["traces"]:
            if relative not in evidence:
                evidence[relative] = digest((root / relative).read_bytes())
        if missing or not traces:
            step["gap"] = "请返回本入口补录关键动作和现场"
        elif not step["expected"].strip():
            step["gap"] = "请在本入口澄清预期并重新转写"
    return dict(path=path.relative_to(root).as_posix(), sha256=digest(raw), evidence_sha256=evidence, **item)


def compare(root, computer_folder, finger_folder):
    root = Path(root).resolve()
    binding = digest((root / "pilot.json").read_bytes())
    sources = {}
    for mode, supplied in zip(MODES, (computer_folder, finger_folder)):
        selected = (root / supplied).absolute()
        if selected.is_dir():
            sources[mode] = _candidate(root, selected, mode, binding)
        else:
            file = candidate_file(selected.parent, selected.name)
            sources[mode] = _candidate(root, selected.parent, mode, binding, file)
    rows = []
    for i, (computer, finger) in enumerate(zip_longest(*(s["steps"] for s in sources.values())), 1):
        differences = [k for k in FIELDS if not computer or not finger or computer[k] != finger[k]]
        rows.append(dict(step=i, computer=computer, finger=finger, differences=differences))
    return dict(sources=sources, rows=rows, pilot_sha256=binding)


def begin_review(root, computer_folder, finger_folder, selected, decisions):
    root = Path(root).resolve()
    active = root / "handoff.json"
    supersedes = None
    if active.exists():
        old = active.read_bytes()
        packet = json.loads(old)
        latest = ReviewStore(root).get(packet["review_id"])
        if (root / "frozen").exists() or latest["version"] <= packet["version"]:
            raise ValueError("本试点已有唯一交接")
        supersedes = digest(old)
    report = compare(root, computer_folder, finger_folder)
    if selected not in MODES:
        raise ValueError("请选择定稿依据的候选")
    notes = {}
    for row in report["rows"]:
        for mode in MODES:
            step = row[mode]
            if step and step["gap"]:
                raise ValueError(f"{mode} 第 {row['step']} 步：{step['gap']}")
        if row["differences"]:
            number = row["step"]
            reason = decisions.get(number, decisions.get(str(number), ""))
            if not isinstance(reason, str) or not reason.strip():
                raise ValueError(f"请记录第 {number} 步差异的业务裁决")
            notes[str(number)] = reason.strip()
    case = report["sources"][selected]["case"]
    pilot = read(root / "pilot.json")
    case = {**case, "data": {"试点数据": pilot["data"], **case["data"]}}
    if supersedes and latest["case"] != case:
        raise ValueError("请先按最新业务修订重新转写并对照候选")
    issues = questions(case)
    if issues:
        raise ValueError("\n".join(issues))
    store = ReviewStore(root)
    key = store.create(case)
    folder = root / "comparisons"
    folder.mkdir(exist_ok=True)
    write(folder / (key + ".json"), dict(**report, selected=selected, decisions=notes, case=case, supersedes=supersedes))
    return store.get(key)


def publish(root, key, version):
    root = Path(root).resolve()
    store = ReviewStore(root)
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        return _publish(root, store, key, version)


def _publish(root, store, key, version):
    record = store.get_final(key, version)
    path = root / "handoff.json"
    if path.exists():
        result = read(path)
        if (result["review_id"], result["version"]) == (key, version):
            if store.get(key)["version"] != version:
                raise ValueError("已交接版本有业务修订，请重新对照")
            return result
        if (root / "frozen").exists():
            raise ValueError("本试点已固化，请复用现有脚本")
    proof = root / "comparisons" / (record["id"] + ".json")
    if not proof.is_file():
        raise ValueError("请选择经过双录制对照的用例")
    report = read(proof)
    previous = path.read_bytes() if path.exists() else None
    if previous is not None:
        old = json.loads(previous)
        latest = store.get(old["review_id"])
        if (digest(previous) != report.get("supersedes") or latest["version"] <= old["version"]
                or latest["case"] != record["case"]):
            raise ValueError("本试点已交接另一个定稿版本，请重新对照")
    if report["case"] != record["case"] or store.get(key)["version"] != version:
        raise ValueError("用例已修改，请重新核对候选并完成两次评审")
    paths = [report["sources"][mode]["path"] for mode in MODES]
    current = compare(root, *paths)
    if current["sources"] != report["sources"] or current["pilot_sha256"] != report["pilot_sha256"]:
        raise ValueError("候选或试点已更改，请重新对照")
    result = dict(review_id=key, version=version, case=record["case"], **current,
                  selected=report["selected"], decisions=report["decisions"])
    # Atomically install only a completely written packet, without overwriting a racing writer.
    with NamedTemporaryFile(dir=root, delete=False) as stream:
        tmp = Path(stream.name)
    try:
        write(tmp, result)
        try:
            if previous is not None:
                history = root / "handoff-history"
                history.mkdir(exist_ok=True)
                archive = history / (digest(previous) + ".json")
                if not archive.exists():
                    tmp.write_bytes(previous)
                    install_once(tmp, archive)
                if archive.read_bytes() != previous:
                    raise ValueError("历史交接摘要不符")
                write(tmp, result)
                os.replace(tmp, path)
            else:
                install_once(tmp, path)
        except FileExistsError:
            if read(path) != result:
                raise ValueError("本试点已交接另一个定稿版本")
    finally:
        tmp.unlink(missing_ok=True)
    return result


def install_once(source, target):
    if os.name == "nt":
        os.rename(source, target)
    else:
        os.link(source, target)
