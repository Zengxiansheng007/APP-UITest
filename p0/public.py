"""Dispatch the workbench and CLI through the Android release's named entry points."""
from importlib import import_module
import json
from pathlib import Path


PACKAGE = Path(__file__).resolve().parent


def catalog():
    return json.loads((PACKAGE / "release.json").read_text(encoding="utf-8"))


def invoke(name, request):
    release = catalog()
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
    return dict(identity, status="returned", result=result, path=str(module_path))
