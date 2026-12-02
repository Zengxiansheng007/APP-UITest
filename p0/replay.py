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
from .publication import ASSETS, publication_lock, read_active
from .explore_entry import matches_publication
from . import verify_entry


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
    release = read_active(root)
    handoff = release["handoff"]
    pilot = load(root / "pilot.json")
    review = dict(id=handoff["review_id"], version=handoff["version"], state="final", case=handoff["case"])
    if (pilot.get("evidence_kind") not in ("simulated", "live") or trace.get("formal") is not True or trace.get("status") != "passed"
            or trace["review"] != review or pilot != trace["pilot"]
            or trace.get("manifest_sha256") != handoff["publication"]["manifest_sha256"]
            or trace.get("evidence_kind") != pilot["evidence_kind"]):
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
        verdict = verify_entry.run(dict(root=str(root), kind="exploration", attempt=path.parent.name,
                                        step=number, review_id=review["id"], version=review["version"]))
        if (verdict["status"] != "passed" or not matches_publication(release, release["source"]["steps"][number - 1], plan)
                or result.get("action_state") not in ("sent", "observed")):
            raise ValueError(f"第 {number} 步原件、动作或发布预期未核实")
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
            if result.get("artifact_sha256", {}).get(field) != sha(file):
                raise ValueError(f"第 {number} 步缺少原件摘要或材料已变更")
            node = explore.locate(raw, plan[selector], pilot["package"])
            if node != result[obj] or (field == "evidence" and
                    (node.get("password") == "true" or node.get(plan["attribute"]) != result["actual"])):
                raise ValueError(f"第 {number} 步控件或实际值与原始现场不符")
            bound[file.relative_to(root).as_posix()] = hashlib.sha256(raw).hexdigest()
    branch = Path(release["branch"])
    for name in ("release.json", *ASSETS):
        bound[str(branch / name)] = sha(branch / name)
    return trace, bound


def render_script(trace, bindings, path, root):
    # Copy only the deterministic driver and assertion operations, pinned at authoring time.
    constants = dict(FIELDS=device.FIELDS, IDENTITY=explore.IDENTITY, READABLE=explore.READABLE,
                     ROOT=str(root), BINDINGS=bindings, EXPLORATION=path, PILOT=trace["pilot"], REVIEW=trace["review"])
    source = ['"""Frozen Android P0. Run this file with --confirm-start after restoring the pilot."""',
              "import argparse, hashlib, json, math, os, re, shlex, subprocess, time, struct, zlib",
              "from datetime import datetime, timezone", "from pathlib import Path",
              "from uuid import uuid4", "import uuid", "import xml.etree.ElementTree as ET"]
    source += [f"{name} = {pformat(value, width=96)}" for name, value in constants.items()]
    source += [inspect.getsource(func) for func in (
        device.encode_input_text, device.apk_digest, device.validate_package, device.adb, device.list_devices,
        device.check_start, device.visible_texts, device.observe, explore.ObservationGap, explore.AndroidDevice,
        explore.validate, explore.locate, explore.run_step)]
    if trace["evidence_kind"] == "simulated":
        from examples import replay_device
        source += [f"{name} = {getattr(replay_device, name)!r}" for name in ("PACKAGE", "BASE_APK", "ORDER", "ROW_BOUNDS")]
        source += [inspect.getsource(replay_device.screenshot), inspect.getsource(replay_device.SimulatedAdb)]
    source.append("def fixed_steps():")
    for step in trace["steps"]:
        source.append(f"    # Reviewed step {step['index']}")
        source.append("    yield " + pformat(step["plan"], width=96))
    source.append(Path(__file__).with_name("fixed_runtime.py.txt").read_text(encoding="utf-8"))
    return "\n\n".join(source)


def freeze(root, exploration_path, approvals, *, reviewed_bindings=None):
    root = Path(root).resolve()
    with publication_lock(root):
        return _freeze(root, exploration_path, approvals, reviewed_bindings)


def _freeze(root, exploration_path, approvals, reviewed_bindings):
    trace, bound = inspect_trace(root, exploration_path)
    if reviewed_bindings is not None and bound != reviewed_bindings:
        raise ValueError("工程师复核后材料已变化，请重新复核")
    if (not isinstance(approvals, list) or len(approvals) != len(trace["steps"])
            or any(not isinstance(note, str) or not note.strip() for note in approvals)):
        raise ValueError("请逐步复核业务规则、定位、动作、等待、断言及实际值并写下依据")
    branch = Path(read_active(root)["branch"])
    target = branch / "tests/frozen"
    if target.exists() or (root / "frozen").exists():
        raise ValueError("本试点已固化，请复用现有脚本")
    exploration = Path(exploration_path).resolve().relative_to(root).as_posix()
    with TemporaryDirectory(dir=target.parent) as tmp:
        folder = Path(tmp) / "frozen"
        folder.mkdir()
        script = folder / "fixed.py"
        script.write_text(render_script(trace, bound, exploration, root), encoding="utf-8")
        compile(script.read_bytes(), str(script), "exec")
        manifest = dict(schema="app.fixed.v1", script_sha256=sha(script), exploration=exploration, bindings=bound,
                        review_id=trace["review"]["id"], version=trace["review"]["version"],
                        approvals=approvals)
        (folder / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2),
                                              encoding="utf-8")
        folder.rename(target)
    return target / "fixed.py"


def inspect_manifest(path):
    """Inspect an archived or current frozen pair without importing the generated Python."""
    path = Path(path).resolve(strict=True)
    manifest = load(path)
    schema = manifest.get("schema", "app.fixed.v1")
    if schema != "app.fixed.v1":
        raise ValueError(f"不兼容的固化清单 {schema}；此入口支持 app.fixed.v1：{path}")
    script = path.with_name("fixed.py")
    if not manifest.get("review_id") or type(manifest.get("version")) is not int:
        raise ValueError(f"固化清单缺少用例身份 {path}")
    if sha(script) != manifest.get("script_sha256"):
        raise ValueError("固化脚本摘要不符，请检查文件")
    return dict(schema=schema, review_id=manifest["review_id"], version=manifest["version"],
                script_sha256=manifest["script_sha256"], script=str(script), manifest=str(path))


def replay(root, confirmed=False, override=None):
    script = Path(read_active(root)["branch"]) / "tests/frozen/fixed.py"
    inspect_manifest(script.with_name("manifest.json"))
    runtime = runpy.run_path(str(script))
    if Path(runtime["ROOT"]) != Path(root).resolve():
        raise ValueError("脚本属于其他试点")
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
