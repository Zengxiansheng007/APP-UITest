"""Exercise an installed APP release with a synthetic PRD, outline decision and review draft."""
import argparse
import json
from pathlib import Path
import subprocess
import sys

from p0.install import SOURCE, diagnose, read, save, sha


def probe(root):
    root = Path(root).resolve()
    root.mkdir(parents=True, exist_ok=False)
    inventory = diagnose(SOURCE)
    assert inventory["ok"], inventory
    receipts = []

    def call(name, body):
        number = len(receipts) + 1
        request = root / f"{number:02d}-{name}.input.json"
        save(request, body)
        command = [sys.executable, "-B", "-m", "p0", "invoke", name, "--request", str(request)]
        proc = subprocess.run(command, cwd=SOURCE, capture_output=True)
        response = json.loads(proc.stdout)
        receipts.append(dict(command=command, exit=proc.returncode, response=response))
        return response

    for name in inventory["platform_entries"]:
        missing = call(name, {})
        assert missing["entry"] == name and missing["status"] in ("invalid", "missing"), missing
        assert missing["reason"]
    text = "模拟 PRD v1。订单列表中点按订单编号，详情显示同一订单编号。"
    prd = root / "PRD.md"
    prd.write_text(text, encoding="utf8")
    outline = dict(module="订单", branches=[["查看详情"]])
    basis = "订单 → 查看详情"
    answer = "模拟评审记录，按本版大纲梳理查看详情。"
    transcript = root / "simulated-outline.json"
    save(transcript, [dict(role="assistant", content=basis), dict(role="user", content=answer)])
    ref = dict(path=transcript.name, sha256=sha(transcript))
    save(root / "decision.json", dict(task="SIM-A001", kind="confirm", outline=outline, evidence=[
        dict(basis=dict(ref, quote=basis), reply=dict(ref, quote=answer))]))
    save(root / "gate.json", dict(task="SIM-A001", module="订单", scope=outline["branches"],
                                  outline=outline, decision="decision.json"))
    rule = dict(id="SIM-P01", title="选中订单编号", path=["查看详情"],
                condition="点按列表中的 SIM-A001", expected="详情显示 SIM-A001",
                sources=[dict(path=prd.name, sha256=sha(prd), locator="模拟 PRD v1 第 1 句")])
    draft = root / "draft.json"
    save(draft, dict(owner=dict(group="模拟", product="订单", system="Android", category="P0", module="订单"),
                     outline_request="gate.json", rules=[rule]))

    def discover(**kwargs):
        return call("app-ui-test", dict(intent="按 PRD 梳理测试点", input=dict(prd=str(prd), **kwargs)))

    assert discover()["result"]["status"] == "needs_outline"
    response = discover(review_request=str(draft), output=str(root / "待评审"))
    assert response["entry"] == "test-point-discovery" and response["routed_by"] == "app-ui-test", response
    assert response["result"]["points"][0]["expected"] == rule["expected"], response
    assert rule["expected"] in Path(response["result"]["path"]).read_text(encoding="utf8")
    prd.write_text(text + " 模拟变更", encoding="utf8")
    assert discover(review_request=str(draft), output=str(root / "过期"))["status"] == "invalid"
    assert not (root / "过期").exists()
    prd.write_text(text, encoding="utf8")
    save(root / "proof.json", dict(origin="synthetic-offline", install=inventory, calls=receipts,
                                  human_review="deferred", device_attempts=0))
    return root / "proof.json"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    print(probe(parser.parse_args().root))
