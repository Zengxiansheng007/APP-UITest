"""Project-local test-case-authoring JSON entry. No device or model dependency."""
import argparse
import json
from pathlib import Path

from .review import ReviewStore, present, questions
from .review_format import TEMPLATE, render_review, translate


def run(request: dict) -> dict:
    if not isinstance(request, dict):
        raise ValueError("请求应为 JSON 对象")
    action = request.get("action")
    if action == "template":
        return translate(TEMPLATE, True)
    if action == "transcribe" and request.get("branch") == "android-appium":
        if request.get("mode") == "finger":
            from .pair_author import transcribe
            return transcribe(request)
        if request.get("mode") != "computer":
            raise ValueError("支持 APP-UITest 保存的电脑录制或同次手机视频与触点原件；独立 Inspector 代码不可转写")
    if not present(request.get("root")):
        raise ValueError("请指定评审工作目录 root")
    branch = request.get("branch", "handwritten")
    if branch not in ("handwritten", "android-appium", "web-playwright"):
        raise ValueError("不支持的用例材料来源")
    if action == "transcribe" and branch == "android-appium" and request.get("mode") == "computer":
        from .computer_entry import open_recording
        return open_recording(request).transcribe(request.get("annotations"))
    store = ReviewStore(Path(request["root"]))
    if action in ("create", "revise"):
        case = translate(request.get("case"), False)
    if action == "create":
        key = store.create(case)
        version = 1
    else:
        key, version = request.get("id"), request.get("version")
        if not present(key) or type(version) is not int or version < 1:
            raise ValueError("请提供用例 id 和正整数 version")
        if action == "revise":
            version = store.revise(key, version, case)["version"]
        elif action in ("confirm_rules", "confirm_full"):
            reviewer, kind = request.get("reviewer"), request.get("evidence_kind")
            if not present(reviewer) or kind not in ("simulated", "human"):
                raise ValueError("请指定 reviewer 和 evidence_kind（simulated 或 human）")
            confirm = store.confirm_rules if action == "confirm_rules" else store.finalize
            confirm(key, version, reviewer, kind)
        elif action != "open":
            raise ValueError("未知的用例评审操作")
    record = store.get(key, version)
    issues = questions(record["case"])
    record.update(questions=issues, confirmations=store.confirmations(key, version),
                  review_text="\n".join(issues) if issues else
                  render_review(record["case"], full=record["state"] != "draft"))
    return record


def main():
    parser = argparse.ArgumentParser(description="项目通用用例编写入口")
    parser.add_argument("request", type=Path, help="UTF-8 JSON 请求")
    args = parser.parse_args()
    try:
        result = run(json.loads(args.request.read_text(encoding="utf-8-sig")))
    except (ValueError, OSError) as exc:
        parser.exit(2, str(exc) + "\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
