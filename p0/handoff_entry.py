"""Compare independently recorded candidates and publish one reviewed business branch."""
from itertools import zip_longest
from pathlib import Path, PureWindowsPath
import re
from tempfile import TemporaryDirectory

from .alignment import align, contains, observations, public_input_value, read_contacts
from .frame_clock import frame_clock
from .case_projection import project
from .computer import read, write
from .handoff import FIELDS, MODES, _candidate
from .publication import ASSETS, case_digest, digest, read_active
from .review import ReviewStore, present, questions


def candidate_path(root, value):
    path = (root / value).resolve(strict=True)
    if path.parent.parent != root / "recordings" or not re.fullmatch(r"candidate(?:-\d+)?(?:-v[0-9a-f]{20,64})?\.json", path.name):
        raise ValueError("请选择本试点录制目录的候选文件")
    return path


def phone_source(root, path, pilot, binding, request):
    item = read(path)
    folder = path.parent
    recording = folder.name
    video = folder / (recording + ".mp4")
    touch = folder / (recording + ".touch.json")
    if (Path(item["video"]).resolve() != video or Path(item["touch"]).resolve() != touch
            or Path(item["case"]["source"]).resolve() != touch or video.resolve() != video or touch.resolve() != touch):
        raise ValueError("候选必须引用本次录屏和触点原件")
    pair = read(touch)
    kind = pilot.get("evidence_kind", "live")
    evidence = {p.relative_to(root).as_posix(): digest(p) for p in (video, touch)}
    if (item["mode"] != "finger" or item["pilot_sha256"] != binding or pair["pilot_sha256"] != binding
            or pair["schema"] != "android-p0/touch-v1" or pair["state"] != "complete" or not pair["ready"]
            or pair["recording_id"] != recording or item["recording_id"] != recording
            or item["evidence_kind"] != kind or pair["evidence_kind"] != kind or pair["serial"] != pilot["serial"]
            or pair["video"]["file"] != video.name or item["video_sha256"] != pair["video"]["sha256"]
            or item["video_sha256"] != evidence[video.relative_to(root).as_posix()]
            or item["touch_sha256"] != evidence[touch.relative_to(root).as_posix()]):
        raise ValueError("请核对试点、录制编号及双原件摘要，缺件请补录")
    if any(pair["pilot"].get(k) != pilot[k] for k in ("package","version","apk_sha256","goal","role","start_state","data","success")):
        raise ValueError("触点文件中的试点信息与绑定不符")
    case = item["case"]
    contacts = {c["event_id"]: c for c in read_contacts(pair)}
    alignment = item.get("alignment", {})
    if not alignment and request.get("verify_existing") is True:
        options = dict(video=str(video), touch=str(touch), ffmpeg=request.get("ffmpeg"))
        if item.get("alignment_anchors"):
            options["anchors"] = item["alignment_anchors"]
        rechecked = align(options)
        alignment = dict(verified=rechecked["verified"], method=rechecked["observation_method"], checks=rechecked["checks"])
        item["rechecked_alignment"] = alignment  # Read-only recovery for earlier candidates with both originals.
    if alignment.get("verified") is not True or not alignment.get("checks"):
        raise ValueError("手机候选缺少独立中段触点核验结果，请从双原件重新转写")
    checks = {c["event_id"]: c for c in alignment["checks"]}
    anchors = item.get("alignment_anchors", pair.get("anchors"))
    times, _, _ = observations(video, pair, request, decode_markers=False)
    for check in alignment["checks"]:
        frame = check.get("frame")
        if type(frame) != int or not 0 <= frame < len(times) or check.get("observed_ms") != times[frame]:
            raise ValueError("独立观察的帧号与原视频帧时间不符")
    clock = frame_clock(video, pair, times, list(contacts.values()), anchors, request)
    used = set()
    if not item["steps"] or len(case["steps"]) != len(item["steps"]):
        raise ValueError("手机候选步骤不完整")
    for index, (step, entry) in enumerate(zip(item["steps"], case["steps"]), 1):
        ids = step["event_ids"]
        start, end = step["video_interval_ms"]
        location = f"{touch.name}#{','.join(ids)} / {video.name} @ {start}–{end} ms"
        if (not ids or len(set(ids)) != len(ids) or not set(ids) <= contacts.keys() or used.intersection(ids)
                or not 0 <= start <= end <= pair["video"]["last_pts_ms"]
                or step["source"] != location or any(step[k] != entry[k] for k in ("action","source","expected","expected_sources"))):
            raise ValueError("候选引用的触点、时段或业务步骤与原件不符")
        used.update(ids)
        expected_start = min(contacts[i]["start_ms"] for i in ids)
        expected_end = max(contacts[i]["end_ms"] for i in ids)
        if [start, end] != [clock.project(stamp) for stamp in (expected_start,expected_end)]:
            raise ValueError("视频时段与原始触点的时间映射不符")
        for event_id in ids:
            check = checks.get(event_id)
            contact = contacts[event_id]
            if contact.get("partial_points"):
                raise ValueError("触点缺少原始按下坐标，请核对或补录")
            point = contact["points"][0]
            xy = [point["x"], point["y"]]
            mapped = clock.project(point["device_ms"])
            if (not check or check.get("passed") is not True or mapped != check["mapped_ms"]
                    or xy != check["xy"] or abs(check["observed_ms"]-mapped) != check["error_ms"]
                    or (clock.uncertainty and clock.error_bound(point["device_ms"], check["observed_ms"]) > 100)
                    or check["error_ms"] > 100 or not contains(check["bounds"], xy)
                    or not contains(check["bounds"], check["observed_xy"])):
                raise ValueError("独立触点核验未通过，请核对中段时差和落点")
        check = checks[ids[0]]
        typed = check.get("typed_input")
        if typed or step["input"] or step.get("input_evidence"):
            if (not typed or len(ids) != 1 or typed.get("public_test_data") is not True
                    or check.get("control") not in ("keyboard-key", "ime-commit")
                    or typed.get("data_ref") != "试点数据" or not public_input_value(pilot["data"]).startswith(typed["after_text"])
                    or entry["data_refs"] != ["试点数据" if step["input"] == pilot["data"] else f"步骤{index}输入"]
                    or case["data"].get(entry["data_refs"][0]) != step["input"] or check["label"] != step["input"]
                    or step.get("input_after", typed["after_text"]) != typed["after_text"]
                    or typed["before_text"] + step["input"] != typed["after_text"]):
                raise ValueError("键入值与原帧观察或专用数据不符")
            frames = step.get("input_evidence", [])
            indices = [typed["before_frame"], check["frame"], typed["after_frame"]]
            if [f["frame"] for f in frames] != indices or not indices[0] < indices[1] < indices[2]:
                raise ValueError("缺少输入框前后与按键的原帧引用")
            for frame in frames:
                at = frame["frame"]
                if type(at) != int or not 0 <= at < len(times) or frame["video_ms"] != times[at]:
                    raise ValueError("键入证据的帧号与原视频帧时间不符")
                name = f"inspection/frame-{frame['frame']}-{frame['video_ms']}ms.png"
                file = folder / name
                if frame["file"] != name or file.resolve() != file or digest(file) != frame["sha256"]:
                    raise ValueError("键入原帧引用或摘要不符")
                evidence[file.relative_to(root).as_posix()] = frame["sha256"]
        step["traces"] = list(evidence)
    return dict(**item, path=path.relative_to(root).as_posix(), sha256=digest(path), evidence_sha256=evidence)


def apply_rules(source, rules):
    """Apply attributed business answers to a comparison copy; retain all recording gaps."""
    case = source["case"]
    original_questions = questions(case)
    seen = set()
    if not isinstance(rules, list):
        raise ValueError("业务澄清须逐项提供步骤、预期与来源")
    for rule in rules:
        if (not isinstance(rule, dict) or rule.keys() - {"step", "expected", "source", "signal"}
                or not {"step", "expected", "source"} <= rule.keys()
                or type(rule["step"]) != int or not 1 <= rule["step"] <= len(source["steps"])
                or rule["step"] in seen or not present(rule["source"]) or not present(rule["expected"])):
            raise ValueError("业务澄清须定位唯一的步骤和依据")
        seen.add(rule["step"])
        index = rule["step"] - 1
        step, entry = source["steps"][index], case["steps"][index]
        if step["expected"] and step["expected"] != rule["expected"]:
            raise ValueError("已有预期与澄清不符，请保留原件并修订转写")
        if "signal" in rule:
            signal = rule["signal"]
            if not isinstance(signal, dict) or "source" in signal:
                raise ValueError("读值绑定应沿用本条业务澄清的来源")
            step["signal"] = entry["signal"] = dict(signal, source=rule["source"])
        claim = dict(expected=rule["expected"], source=rule["source"])
        entry["expected_sources"] = [*entry.get("expected_sources", []), claim]
        step.update(expected=rule["expected"], expected_sources=entry["expected_sources"])
        entry["expected"] = rule["expected"]
        if step["gap"] in ("请在本入口澄清预期并重新转写", "请澄清本步业务成功条件"):
            step["gap"] = ""
    if "questions" in source:
        source["questions"] = [q for q in source["questions"] if q not in original_questions] + questions(case)


def compare(root, request):
    pilot = read(root / "pilot.json")
    binding = digest(root / "pilot.json")
    pc, phone = [candidate_path(root, request[m + "_candidate"]) for m in MODES]
    if not re.fullmatch(r"candidate(?:-v[0-9a-f]{20,64})?\.json", pc.name):
        raise ValueError("请选择电脑操控入口的候选")
    computer = _candidate(root, pc.parent, "computer", binding, pc)
    if (read(pc.parent / "computer.json")["pilot"] != pilot
            or computer["evidence_kind"] != pilot.get("evidence_kind", "live")):
        raise ValueError("电脑录制与当前试点不符")
    annotation_file = computer.get("annotations_file", "annotations.json")
    if not re.fullmatch(r"annotations(?:-v[0-9a-f]{20,64})?\.json", annotation_file):
        raise ValueError("电脑注释须属于同次录制")
    annotations_path = pc.parent / annotation_file
    notes = read(annotations_path) if annotations_path.exists() else {}
    if notes:
        computer["evidence_sha256"][annotations_path.relative_to(root).as_posix()] = digest(annotations_path)
    for i, step in enumerate(computer["steps"], 1):
        path = pc.parent / f"event-{i:04d}.json"
        if path.is_file():
            event = read(path)
            if step["input"] != (event["value"] if event["kind"] == "input" else ""):
                raise ValueError("电脑步骤的输入与原事件不符")
            note = notes.get(str(i), {})
            if (step["expected"] != note.get("expected", "").strip()
                    or (note.get("action", "").strip() and step["action"] != note["action"].strip())):
                raise ValueError("电脑候选与原事件的业务注释不符")
    finger = phone_source(root, phone, pilot, binding, request)
    if request.get("functional_view") is True and finger.get("functional_case"):
        from .pair_author import functional_view
        raw_questions = questions(finger["case"])
        projected, steps = functional_view(finger)
        if projected != finger["functional_case"]:
            raise ValueError("功能用例与原始按键证据不符")
        finger = dict(finger, case=projected, steps=steps,
                      questions=[q for q in finger["questions"] if q not in raw_questions] + questions(projected))
    sources = dict(computer=computer, finger=finger)
    rules = request.get("step_rules", {})
    if not isinstance(rules, dict) or rules.keys() - sources.keys():
        raise ValueError("业务澄清须按 computer 和 finger 提供")
    for mode, source in sources.items():
        if mode in rules:
            apply_rules(source, rules[mode])
        case = source["case"]
        if (case["title"] != pilot["goal"] or case["role"] != pilot["role"]
                or case["preconditions"] != pilot["start_state"] or case["data"].get("试点数据") != pilot["data"]):
            raise ValueError("候选与绑定的核心业务、角色、数据或起点不符")
        for step, entry in zip(source["steps"], case["steps"]):
            step["business_data"] = {k:v for k,v in case["data"].items()
                                     if k in entry["data_refs"] or (v and v in entry["action"])}
    rows = []
    for i, (a, b) in enumerate(zip_longest(computer["steps"], finger["steps"]), 1):
        differences = [k for k in (*FIELDS,"business_data") if a is None or b is None or a[k] != b[k]]
        if a and b and a.get("signal") != b.get("signal"):
            differences.append("signal")
        rows.append(dict(step=i, computer=a, finger=b, differences=differences))
    return dict(sources=sources, rows=rows, pilot_sha256=binding, **({"step_rules":rules} if rules else {}),
                **({"functional_view": True} if request.get("functional_view") is True else {}))


def resolve_comparison(root, request):
    report = compare(root, request)
    selected = request["selected"]
    decisions = request["decisions"]
    if selected not in MODES or not isinstance(decisions, dict):
        raise ValueError("请选择候选并按步骤提供裁决")
    for source in report["sources"].values():
        issues = source.get("questions", []) + questions(source["case"])
        if issues:
            raise ValueError("请澄清业务规则或补录证据：" + "；".join(issues))
        if any(step["gap"] for step in source["steps"]):
            raise ValueError("关键动作有缺证，请在原入口补录")
    notes = {}
    for row in report["rows"]:
        key = str(row["step"])
        if row["differences"]:
            if not present(decisions.get(key, decisions.get(row["step"]))):
                raise ValueError(f"请填写第 {key} 步的业务差异裁决及依据")
            notes[key] = decisions.get(key, decisions.get(row["step"])).strip()
    return dict(**report, selected=selected, decisions=notes, case=report["sources"][selected]["case"])


def segment(value):
    if (not present(value) or value in (".", "..") or re.search(r'[<>:"/\\|?*\x00-\x1f]', value)
            or value.endswith((".", " ")) or PureWindowsPath(value).is_reserved()):
        raise ValueError("业务目录标识无效")
    return value


def branch_path(request, key):
    parts = request["branch"]
    if not isinstance(parts, list) or len(parts) < 5:
        raise ValueError("请提供项目组、产品、系统、各层模块及功能")
    base = Path(request.get("asset_root", "D:/APP-UITest")).resolve()
    branch = base.joinpath(*(segment(p) for p in parts), "cases", segment(key), "branches",
                           segment(request.get("branch_id", "main")))
    if branch.resolve() != branch:
        raise ValueError("业务分支不能跨目录重定向")
    return branch


def proof_path(root, key, version):
    return root / "comparisons" / f"{segment(key)}-v{version}.json"


def apply_reviewed_data(report, revised, reason):
    """Tie a new data choice to the same recorded actions and preserve both versions."""
    source = report["case"]
    if not present(reason) or questions(revised):
        raise ValueError("请填写改用新版测试数据的理由并补全业务字段")
    if (any(source[k] != revised[k] for k in ("title", "role", "preconditions", "source"))
            or source["data"].keys() != revised["data"].keys()
            or len(source["steps"]) != len(revised["steps"])):
        raise ValueError("数据修订须保留原业务目标、来源和步骤")
    replacements = {v: revised["data"][k] for k, v in source["data"].items() if revised["data"][k] != v}
    if not replacements:
        raise ValueError("业务动作或规则已有变化，请重新对照对应候选")
    pattern = re.compile("|".join(re.escape(v) for v in sorted(replacements, key=len, reverse=True)))
    for before, after in zip(source["steps"], revised["steps"]):
        if (before.get("signal") != after.get("signal")
                or before["source"] != after["source"] or before["data_refs"] != after["data_refs"]
                or any(after[k] != pattern.sub(lambda m: replacements[m.group()], before[k])
                       for k in ("action","expected"))):
            raise ValueError("数据修订须沿用已有步骤和规则，只能替换业务数据")
    report.update(case=revised, revision_reason=reason)


def begin(root, request):
    result = resolve_comparison(root, request)
    store = ReviewStore(root)
    active = root / "handoff.json"
    if active.exists():
        old = read_active(root)["handoff"]
        key, version = old["review_id"], old["version"]
        if (root / "frozen").exists() or (Path(old["publication"]["branch"]) / "tests/frozen").exists():
            raise ValueError("此试点已固化，无法重新交接")
        latest = store.get(key)
        if latest["version"] > version:
            if latest["state"] != "draft":
                raise ValueError("请先对照新版草稿，再进行两次确认")
            if latest["case"] != result["case"]:
                apply_reviewed_data(result, latest["case"], request.get("revision_reason"))
            version = latest["version"]
        else:
            if latest["case"] == result["case"]:
                raise ValueError("该业务版本已交接")
            version = store.revise(key, version, result["case"])["version"]
    else:
        key, version = store.create(result["case"]), 1
    proof = proof_path(root, key, version)
    proof.parent.mkdir(exist_ok=True)
    if proof.exists() and read(proof) != result:
        raise ValueError("版本已关联另一份对照，请创建新修订")
    write(proof, result)
    return store.get(key, version)


def publish(root, request):
    key, version = request["id"], request["version"]
    if type(version) is not int or version < 1:
        raise ValueError("版本须为正整数")
    branch = branch_path(request, key)
    if (read(root / "pilot.json").get("evidence_kind") == "simulated"
            and branch.is_relative_to(Path("D:/APP-UITest").resolve())):
        raise ValueError("模拟试点请指定独立的 asset_root")
    store = ReviewStore(root)
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")  # Serialize competing releases and review changes for this pilot.
        record = store.get_final(key, version)
        if store.get(key)["version"] != version:
            raise ValueError("请选择最新评审版本")
        confirmations = store.confirmations(key, version)
        kind = "simulated" if read(root / "pilot.json").get("evidence_kind") == "simulated" else "human"
        if ([c["stage"] for c in confirmations] != ["rules","full"]
                or any(c["evidence_kind"] != kind for c in confirmations)):
            raise ValueError("规则和全文确认来源须与试点类型一致")
        handoff = root / "handoff.json"
        old = read(handoff) if handoff.exists() else None
        if old:
            if old["review_id"] != key or old["publication"]["branch"] != str(branch):
                raise ValueError("本试点已绑定另一个用例或分支")
            if old["version"] == version:
                active = read_active(root)["handoff"]
                # Historical packets remain usable without regenerating or upgrading their receipts.
                if active["case"] != record["case"] or active.get("confirmations") != confirmations:
                    raise ValueError("已有交接与双评审回执不符")
                for source in active["sources"].values():
                    files = {**source["evidence_sha256"], source["path"]: source["sha256"]}
                    for relative, expected in files.items():
                        path = (root / relative).resolve(strict=True)
                        if not path.is_relative_to(root / "recordings") or digest(path) != expected:
                            raise ValueError("已有交接的来源摘要不符")
                return active
            if (root / "frozen").exists() or (branch / "tests/frozen").exists() or old["version"] > version:
                raise ValueError("已固化或选定版本已过期")
        proof = read(proof_path(root, key, version))
        candidates = {m + "_candidate": proof["sources"][m]["path"] for m in MODES}
        checked = resolve_comparison(root, dict(**candidates, selected=proof["selected"], decisions=proof["decisions"],
                                                step_rules=proof.get("step_rules", {}),
                                                functional_view=proof.get("functional_view", False),
                                                verify_existing="rechecked_alignment" in proof["sources"]["finger"],
                                                ffmpeg=request.get("ffmpeg")))
        if "revision_reason" in proof:
            apply_reviewed_data(checked, record["case"], proof["revision_reason"])
        if checked != proof or checked["case"] != record["case"]:
            raise ValueError("评审后候选、原件或业务内容已变更，请重新对照")
        packet = dict(**proof, review_id=key, version=version, confirmations=confirmations)
        return install(root, branch, packet, old)


def install(root, branch, packet, old):
    branch.parent.mkdir(parents=True, exist_ok=True)
    case = packet["case"]
    key, version = packet["review_id"], packet["version"]
    with TemporaryDirectory(dir=branch.parent) as stage:
        path = Path(stage) / "branch"
        for name in ASSETS:
            (path / name).parent.mkdir(parents=True, exist_ok=True)
        source, data, human = project(case, key, version, branch.name)
        write(path / ASSETS[0], source)
        write(path / ASSETS[1], data)
        (path / ASSETS[2]).write_text(human, encoding="utf-8")
        manifest = dict(schema="app-uitest.release.v1", state="active", branch_id=branch.name, review_id=key,
                        version=version, pilot_sha256=packet["pilot_sha256"], case_sha256=case_digest(case),
                        handoff_sha256=case_digest(packet),
                        files={name: digest(path / name) for name in ASSETS})
        write(path / "release.json", manifest)
        stamp = digest(path / "release.json")
        packet["publication"] = dict(branch=str(branch), manifest_sha256=stamp)
        # A retry can resume after either directory rename or before the final atomic pointer write.
        history = None
        installed = False
        try:
            if old:
                history = branch.parent.parent / "history" / branch.name / ("v" + str(old["version"]))
                if history.resolve() != history:
                    raise ValueError("历史目录不能跨目录重定向")
                if not history.exists():
                    read_active(root)  # Never archive a damaged release.
                    history.parent.mkdir(parents=True, exist_ok=True)
                    branch.rename(history)
                original = history / "release-at-publication.json"
                if not original.exists():
                    if digest(history / "release.json") != old["publication"]["manifest_sha256"]:
                        raise ValueError("旧版本归档清单不匹配")
                    (history / "release.json").rename(original)
                if digest(original) != old["publication"]["manifest_sha256"]:
                    raise ValueError("历史版本指纹不符")
                historical = dict(read(original), state="superseded", superseded_by=version)
                write(history / "release.json", historical)
                archived = dict(old, publication=dict(branch=str(history), manifest_sha256=digest(history / "release.json")))
                write(history / "handoff.json", archived)
            if branch.exists():
                if (digest(branch / "release.json") != stamp
                        or any(digest(branch / name) != manifest["files"][name] for name in ASSETS)):
                    raise ValueError("目标业务分支已包含其他内容")
            else:
                path.rename(branch)
            installed = True
            write(root / "handoff.json", packet)
        except OSError:
            # Restore the prior state on an ordinary write failure. An abrupt process exit
            # is recoverable by retry from the existing branch and checksummed history.
            if installed:
                branch.rename(Path(stage) / "uncommitted")
            if history and history.exists() and not branch.exists():
                original = history / "release-at-publication.json"
                if original.exists():
                    original.replace(history / "release.json")
                history.rename(branch)
            raise
    return packet


def run(request):
    root = Path(request["root"]).resolve(strict=True)
    action = request["action"]
    if action == "compare":
        return compare(root, request)
    if action == "begin_review":
        return begin(root, request)
    if action == "publish":
        from .publication import publication_lock
        with publication_lock(root):
            return publish(root, request)
    if action == "open":
        return read_active(root)
    raise ValueError("请选择 compare、begin_review、publish 或 open")
