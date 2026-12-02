"""Dispatch the workbench and CLI through the Android release's named entry points."""
from importlib import import_module
import json
from pathlib import Path


PACKAGE = Path(__file__).resolve().parent


def catalog():
    return json.loads((PACKAGE / "release.json").read_text(encoding="utf-8"))


INTENTS = (
    ("test-point-discovery", ("测试点", "梳理范围")),
    ("test-case-authoring", ("转写", "转为", "转成", "手写用例", "规则评审", "全文评审")),
    ("app-report", ("报告",)),
    ("app-verify", ("断言", "核验读值", "复核读值")),
    ("app-evidence", ("原件", "证据索引", "现场证据")),
    ("app-handoff", ("交接", "对照候选", "发布定稿")),
    ("app-script-build", ("固化", "编写脚本")),
    ("app-replay", ("独立回放", "错误预期对照", "正向回放")),
    ("app-explore", ("探索",)),
    ("app-record", ("录制", "手录", "重开录制")),
    ("app-prepare", ("起点", "绑定试点", "准备设备")),
)


def dispatch(request, router="app-uitest"):
    if not isinstance(request, dict):
        return dict(owner="app-uitest", entry=router, status="invalid", reason="总入口请求须为 JSON 对象")
    if request.get("platform", "android") not in ("android", "app"):
        return dict(owner="app-uitest", entry=router, status="missing", reason="请选择所需平台自身的入口")
    intent = str(request.get("intent", ""))
    target = request.get("entry") or next((name for name, terms in INTENTS if any(t in intent for t in terms)), None)
    if not isinstance(target, str) or target not in catalog()["entries"]:
        return dict(owner="app-uitest", entry=router, status="missing", reason="请说明本次任务或指定完整承办入口")
    body = request.get("input", {})
    if isinstance(body, dict) and target == "test-case-authoring" and any(t in intent for t in ("转写","转为","转成")):
        body = dict(body)
        body.setdefault("action", "transcribe")
        body.setdefault("branch", "android-appium")
        body.setdefault("mode", "finger" if ("touch" in body or "video" in body or "手录" in intent) else "computer")
    return dict(invoke(target, body), routed_by=router)


def invoke(name, request):
    release = catalog()
    root_skill = release.get("root_skill", release["owner"])
    router = root_skill if name in ("APP-UI-TEST", "app-ui-test") else release["owner"]
    if name in ("APP-UI-TEST", "app-ui-test", "app-uitest"):
        name = root_skill
    bindings = {}
    if release.get("installation_lock") and name in (*release["entries"], root_skill, "android-p0-workbench"):
        from .install import resolve_entry
        try:
            bindings = resolve_entry(PACKAGE.parent, name, release)
        except (OSError, KeyError, ValueError) as exc:
            return dict(owner=release["owner"], entry=name, entry_version=release["entries"].get(name, release)["version"],
                        status="missing", reason=str(exc))
    if name in (root_skill, "android-p0-workbench"):
        return dispatch(request, router)
    entry = release["entries"].get(name)
    if entry is None:
        return dict(owner=release["owner"], entry=name, status="missing", reason="当前 APP 发布未登记此入口")
    identity = dict(owner=release["owner"], entry=name, entry_version=entry["version"])
    path = PACKAGE.parent / entry["skill"]
    module_path = PACKAGE / (entry["module"] + ".py")
    for required in (path, module_path):
        if not required.is_file():
            return dict(identity, status="missing", reason="当前 APP 发布缺少入口文件", path=str(required))
    if not isinstance(request, dict):
        return dict(identity, status="invalid", reason="请求须为 JSON 对象")
    try:
        result = import_module("." + entry["module"], __package__).run(request)
    except (ValueError, TypeError, KeyError, OSError, RuntimeError, ImportError) as exc:
        return dict(identity, status="invalid", reason=str(exc), path=str(module_path))
    return dict(identity, status="returned", result=result, path=str(module_path), upstream=bindings)
