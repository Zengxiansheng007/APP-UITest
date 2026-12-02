"""Build a reproducible offline preparation request in a dedicated trial directory."""
import argparse
import json
from pathlib import Path


def make_request(root):
    root = Path(root).resolve()
    root.mkdir(parents=True, exist_ok=True)
    apk = root / "simulation-only.apk"
    fixture = b"fixture"
    if apk.exists() and apk.read_bytes() != fixture:
        raise ValueError("模拟样本文件路径已被其他文件占用")
    apk.write_bytes(fixture)
    pilot = dict(serial="SIM-01", apk=str(apk), package="cn.example.orders", version="1.0",
                 activity="cn.example.orders.Home", start_text="查询订单", goal="按编号查回订单详情",
                 role="查询员", data="SIM-A001", start_state="已登录订单列表", mode="read",
                 success="详情显示 SIM-A001", recovery="返回列表并清空查询条件")
    observation = dict(serial="SIM-01", package="cn.example.orders", version="1.0",
                       activity="cn.example.orders.Home", texts=["查询订单"],
                       apk_sha256="f16d05ec6b29248d2c61adb1e9263f78e4f7bace1b955014a2d17872cfe4064d")
    return dict(root=str(root), action="bind", evidence_kind="simulated", pilot=pilot,
                observation=observation, context=dict(role="查询员", data="SIM-A001", start_state="已登录订单列表"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    args = parser.parse_args()
    request = make_request(args.root)
    path = args.root / "prepare-request.json"
    path.write_text(json.dumps(request, ensure_ascii=False, indent=2), encoding="utf-8")
    print(path)
