"""Create one fixed Python script from an engineer-reviewed exploration trace."""
import argparse
import hashlib
import inspect
import json
from pathlib import Path
from pprint import pformat
import runpy
from tempfile import TemporaryDirectory

from . import device, explore
from .review import ReviewStore


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def inspect_trace(root, exploration_path):
    root = Path(root).resolve()
    path = Path(exploration_path).resolve(strict=True)
    if path.name != "report.json" or path.parent.parent != (root / "explorations").resolve():
        raise ValueError("请选择当前试点的探索报告")
    trace = load(path)
    handoff = load(root / "handoff.json")
    pilot = load(root / "pilot.json")
    key, version = handoff["review_id"], handoff["version"]
    store = ReviewStore(root)
    review = store.get_final(key, version)
    if (trace.get("formal") is not True or trace.get("status") != "passed"
            or trace["review"] != review or store.get(key) != review
            or review["case"] != handoff["case"] or pilot != trace["pilot"]
            or sha(root / "pilot.json") != handoff["pilot_sha256"]):
        raise ValueError("请回准备或探索环节：定稿、试点绑定或探索状态不符")
    steps = trace["steps"]
    case = review["case"]
    if not steps or len(steps) != len(case["steps"]):
        raise ValueError("请回探索环节补齐全部步骤")
    bound = {file.relative_to(root).as_posix(): sha(file)
             for file in [root / "handoff.json", root / "pilot.json", path]}
    for number, (step, reviewed) in enumerate(zip(steps, case["steps"]), 1):
        plan, result = step["plan"], step["result"]
        explore.validate(plan)
        if (step["index"] != number or step["reviewed"] != reviewed
                or result["status"] != "passed" or result["expected"] != plan["expected"]
                or result["actual"] != plan["expected"] or result["before"] == result["evidence"]):
            raise ValueError(f"第 {number} 步未形成与计划一致的独立比较")
        if plan["action"] == "input" and plan["value"] not in [case["data"][r] for r in reviewed["data_refs"]]:
            raise ValueError(f"第 {number} 步输入与定稿数据不符")
        for field, selector, obj in [("before", "target", "object"), ("evidence", "read", "read_object")]:
            file = (path.parent / result[field]).resolve(strict=True)
            if file.parent != path.parent or file.suffix != ".xml":
                raise ValueError("现场文件不属于本次探索")
            raw = file.read_bytes()
            node = explore.locate(raw, plan[selector], pilot["package"])
            if node != result[obj] or (field == "evidence" and
                    (node.get("password") == "true" or node.get(plan["attribute"]) != result["actual"])):
                raise ValueError(f"第 {number} 步控件或实际值与原始现场不符")
            bound[file.relative_to(root).as_posix()] = hashlib.sha256(raw).hexdigest()
    return trace, bound


def render_script(trace, bindings, path):
    # Copy only the deterministic driver and assertion operations, pinned at authoring time.
    constants = dict(FIELDS=device.FIELDS, IDENTITY=explore.IDENTITY, READABLE=explore.READABLE,
                     BINDINGS=bindings, EXPLORATION=path, PILOT=trace["pilot"], REVIEW=trace["review"])
    source = ['"""Frozen Android P0. Run this file with --confirm-start after restoring the pilot."""',
              "import argparse, hashlib, json, math, os, re, shlex, sqlite3, subprocess, time",
              "from datetime import datetime, timezone", "from pathlib import Path",
              "from uuid import uuid4", "import uuid", "import xml.etree.ElementTree as ET"]
    source += [f"{name} = {pformat(value, width=96)}" for name, value in constants.items()]
    source += [inspect.getsource(func) for func in (
        device.encode_input_text, device.apk_digest, device.validate_package, device.adb, device.list_devices,
        device.check_start, device.observe, explore.ObservationGap, explore.AndroidDevice,
        explore.validate, explore.locate, explore.run_step)]
    source.append("def fixed_steps():")
    for step in trace["steps"]:
        source.append(f"    # Reviewed step {step['index']}")
        source.append("    yield " + pformat(step["plan"], width=96))
    source.append(Path(__file__).with_name("fixed_runtime.py.txt").read_text(encoding="utf-8"))
    return "\n\n".join(source)


def freeze(root, exploration_path, approvals, *, reviewed_bindings=None):
    root = Path(root).resolve()
    with ReviewStore(root).connection() as db:
        db.execute("BEGIN IMMEDIATE")
        return _freeze(root, exploration_path, approvals, reviewed_bindings)


def _freeze(root, exploration_path, approvals, reviewed_bindings):
    trace, bound = inspect_trace(root, exploration_path)
    if reviewed_bindings is not None and bound != reviewed_bindings:
        raise ValueError("工程师复核后材料已变化，请重新复核")
    if (not isinstance(approvals, list) or len(approvals) != len(trace["steps"])
            or any(not isinstance(note, str) or not note.strip() for note in approvals)):
        raise ValueError("请逐步复核业务规则、定位、动作、等待、断言及实际值并写下依据")
    target = root / "frozen"
    if target.exists():
        raise ValueError("本试点已固化，请复用现有脚本")
    exploration = Path(exploration_path).resolve().relative_to(root).as_posix()
    with TemporaryDirectory(dir=root) as tmp:
        folder = Path(tmp) / "frozen"
        folder.mkdir()
        script = folder / "fixed.py"
        script.write_text(render_script(trace, bound, exploration), encoding="utf-8")
        compile(script.read_bytes(), str(script), "exec")
        manifest = dict(script_sha256=sha(script), exploration=exploration, bindings=bound,
                        review_id=trace["review"]["id"], version=trace["review"]["version"],
                        approvals=approvals)
        (folder / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2),
                                              encoding="utf-8")
        folder.rename(target)
    return target / "fixed.py"


def replay(root, confirmed=False, override=None):
    script = Path(root).resolve() / "frozen/fixed.py"
    if sha(script) != load(script.with_name("manifest.json"))["script_sha256"]:
        raise ValueError("固化脚本摘要不符，请检查文件")
    runtime = runpy.run_path(str(script))
    return runtime["execute"](confirmed, override)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--confirm-start", action="store_true")
    parser.add_argument("--override", nargs=2, metavar=("STEP", "EXPECTED"),
                        help="在独立运行副本中覆盖一个步骤的预期")
    args = parser.parse_args()
    try:
        override = (int(args.override[0]), args.override[1]) if args.override else None
        report = replay(args.root, args.confirm_start, override)
    except (ValueError, OSError) as exc:
        parser.exit(2, f"{exc}\n")
    print(report)
    return 0 if load(report)["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
