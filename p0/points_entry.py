"""Forward Android PRD intake and review drafts to the private discovery release."""
import json
import os
from pathlib import Path
import subprocess
import sys

from .install import read, sha


def run(request):
    if not request.get("prd"):
        raise ValueError("请提供本次 PRD 文件路径 prd")
    prd = Path(request["prd"]).resolve(strict=True)
    if not prd.read_text(encoding="utf-8-sig").strip():
        raise ValueError("PRD 内容为空")
    package = Path(__file__).resolve().parents[1] / "private/upstream/test-point-discovery"
    skill = package / "SKILL.md"
    if not skill.is_file():
        raise ValueError(f"请安装锁定的 test-point-discovery：{skill}")
    context = dict(prd=str(prd), prd_sha256=sha(prd), skill=str(skill))
    if not request.get("review_request"):
        return dict(context, status="needs_outline", instructions=skill.read_text(encoding="utf-8-sig"),
                    next="依照本版说明核对 PRD，确认模块大纲；阶段 6 提供 review_request 和新的 output 目录")
    bundle = Path(request["review_request"]).resolve(strict=True)
    output = Path(request["output"]).resolve()
    draft = read(bundle)
    # Bind this invocation's actual PRD to at least one cited rule before writing the draft.
    if not any((bundle.parent / ref["path"]).resolve() == prd and ref["sha256"] == context["prd_sha256"]
               for rule in draft["rules"] for ref in rule["sources"]):
        raise ValueError("当前待评测试点缺少本次 PRD 的原文引用")
    script = package / "scripts/review_bundle.py"
    proc = subprocess.run([sys.executable, "-B", "-X", "utf8", str(script), "build", str(bundle), str(output)],
                          cwd=package, env=dict(os.environ, PYTHONPATH="", PYTHONNOUSERSITE="1"),
                          capture_output=True, encoding="utf8")
    if proc.returncode:
        raise ValueError(proc.stderr.strip() or proc.stdout.strip())
    packet = read(output / "review.json")
    return dict(context, status="pending_review", points=packet["rules"], version=packet["version"],
                path=str(output / "人工稿.md"), agent=str(output / "Agent入口.md"), loader=str(script))
