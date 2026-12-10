"""Reviewed-case exploration session shared by the workbench and stdio MCP."""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import os
import tempfile
from uuid import uuid4

from .device import apk_digest, check_start, load_pilot, observe
from .explore import AndroidDevice, run_step
from .review import ReviewStore


def save_json(path, value):
    handle, name = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    temporary = Path(name)
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            json.dump(value, stream, ensure_ascii=False, indent=2)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def load_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


class Exploration:
    def __init__(self, root):
        self.root = Path(root)
        self.selection = self.root / "exploration-selection.json"
        self.report_path = None

    def select(self, key, version, formal=True):
        choice = dict(id=key, version=version, formal=formal)
        self.context(choice)
        save_json(self.selection, choice)
        self.report_path = None

    def context(self, choice=None):
        choice = choice if choice is not None else load_json(self.selection)
        store = ReviewStore(self.root)
        review = store.get_final(choice["id"], choice["version"])
        if review != store.get(choice["id"]):
            raise ValueError("用例有更新，请回规则与全文评审")
        pilot = load_pilot(self.root)
        if choice["formal"]:
            path = self.root / "handoff.json"
            if not path.is_file():
                raise ValueError("请先完成两份候选对照与唯一正式交接")
            handoff = load_json(path)
            digest = hashlib.sha256((self.root / "pilot.json").read_bytes()).hexdigest()
            if (handoff.get("review_id"), handoff.get("version"), handoff.get("case"),
                handoff.get("pilot_sha256")) != (review["id"], review["version"], review["case"], digest):
                raise ValueError("选择与正式交接或试点绑定不符，请回准备环节")
        return dict(review=review, formal=choice["formal"], pilot=pilot)

    def prepare(self, confirmed):
        context = self.context()
        if confirmed is not True:
            raise ValueError("请先核对角色、数据和起点")
        pilot = context["pilot"]
        if pilot.get("apk_sha256") and apk_digest(pilot["apk"]) != pilot["apk_sha256"]:
            raise ValueError("本地 APK 已变化，请回准备环节")
        errors = check_start(pilot, observe(pilot))
        if errors:
            raise ValueError("回准备环节：" + "；".join(errors))
        self.device = AndroidDevice(pilot)
        folder = self.root / "explorations" / uuid4().hex
        folder.mkdir(parents=True)
        self.report_path = folder / "report.json"
        self.report = dict(**context, status="running", steps=[],
                           started=datetime.now(timezone.utc).isoformat())
        save_json(self.report_path, self.report)
        return context

    def active(self, *, pending=False):
        if not self.report_path or self.report["status"] not in (("running", "pending") if pending else ("running",)):
            raise ValueError("请先从约定起点准备一次新探索")
        if any(value != self.report[key] for key, value in self.context().items()):
            raise ValueError("试点或定稿已变更，请回准备环节")

    def page(self):
        self.active(pending=True)
        return self.device.snapshot().decode("utf-8")

    def step(self, plan):
        self.active(pending=True)
        retry = self.report["status"] == "pending"
        if retry and self.report["steps"][-1]["result"].get("action_state") != "not-sent":
            raise ValueError("动作可能已发送，请只复查断言或恢复约定起点")
        index = len(self.report["steps"]) - int(retry)
        case = self.report["review"]["case"]
        reviewed = case["steps"][index]
        if plan.get("action") == "input":
            if plan.get("value") not in [case["data"][ref] for ref in reviewed["data_refs"]]:
                raise ValueError("输入必须来自本定稿步骤引用的测试数据")
        result = run_step(self.device, plan, self.report_path.parent)
        if retry:
            step = self.report["steps"][-1]
            step.setdefault("attempts", []).append(dict(plan=step["plan"], result=step["result"]))
            step.update(plan=plan, result=result)
        else:
            self.report["steps"].append(dict(index=index + 1, reviewed=reviewed, plan=plan, result=result))
        return self.finish(result)

    def resume(self):
        self.active(pending=True)
        if self.report["status"] != "pending":
            raise ValueError("仅可复查待确认步骤")
        step = self.report["steps"][-1]
        previous = step["result"]
        result = run_step(self.device, step["plan"], self.report_path.parent, previous=previous)
        step.setdefault("attempts", []).append(dict(plan=step["plan"], result=previous))
        step["result"] = result
        return self.finish(result)

    def finish(self, result):
        self.report["status"] = result["status"]
        if result["status"] == "passed" and len(self.report["steps"]) < len(self.report["review"]["case"]["steps"]):
            self.report["status"] = "running"
        save_json(self.report_path, self.report)
        return result
