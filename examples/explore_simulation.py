"""Create a reviewed one-step sample or drive the same public entry for a #6 publication."""
import argparse
import json
from pathlib import Path

from examples.prepare_simulation import make_request
from p0.case_projection import project
from p0.exploration import save_json
from p0.public import invoke
from p0.publication import ASSETS, case_digest, digest
from p0.review import ReviewStore

PACKAGE = "cn.example.orders"
ROW = PACKAGE + ":id/order_SIM_A001"
DETAIL = PACKAGE + ":id/detail_number"


def make_begin(preparation, handoff):
    plan = dict(action="tap", target={"resource-id": ROW}, read={"resource-id": DETAIL},
                attribute="text", expected="SIM-A001", timeout_s=0, on_timeout="failed")
    return dict(root=preparation["root"], context=preparation["context"], observation=preparation["observation"],
                action="begin", evidence_kind="simulated", review_id=handoff["review_id"],
                version=handoff["version"], sessionId=preparation["observation"]["serial"] + "-session", plans=[plan])


def make_trial(root):
    root = Path(root).resolve()
    if root.exists() and any(root.iterdir()):
        raise ValueError("请使用独立空目录生成 #7 单步模拟发布样本")
    preparation = make_request(root)
    if invoke("app-prepare", preparation)["result"]["status"] != "ready":
        raise ValueError("模拟起点不符")
    step = dict(action="点击 SIM-A001 订单行", expected="详情显示 SIM-A001",
                data_refs=["编号", "角色"], source="隔离的 #7 单步样本")
    case = dict(title="查看指定订单详情", role="查询员", preconditions="已登录订单列表",
                data={"编号": "SIM-A001", "角色": "查询员"}, source=step["source"], steps=[step])
    store = ReviewStore(root)
    key = store.create(case)
    store.confirm_rules(key, 1, "模拟规则评审", "simulated")
    store.finalize(key, 1, "模拟全文评审", "simulated")
    branch = root / "sample-publication"
    for name in ASSETS:
        (branch / name).parent.mkdir(parents=True, exist_ok=True)
    branch_id = "orders-simulated"
    source, data, human = project(case, key, 1, branch_id)
    save_json(branch / ASSETS[0], source)
    save_json(branch / ASSETS[1], data)
    (branch / ASSETS[2]).write_text(human, encoding="utf-8")
    binding = dict(review_id=key, version=1, pilot_sha256=digest(root / "pilot.json"))
    save_json(branch / "release.json", dict(schema="app-uitest.release.v1", state="active", branch_id=branch_id, **binding,
              files={name: digest(branch / name) for name in ASSETS}, case_sha256=case_digest(case)))
    packet = dict(**binding, case=case, publication=dict(branch=str(branch), manifest_sha256=digest(branch / "release.json")))
    save_json(root / "handoff.json", packet)
    return make_begin(preparation, packet)


def xml(resource, value):
    return (f'<hierarchy><android.widget.TextView class="android.widget.TextView" package="{PACKAGE}" '
            f'resource-id="{resource}" text="{value}" bounds="[16,135][304,189]"/></hierarchy>')


def result_for(tool, args, tapped, fault):
    if tool == "appium_mobile_device_info" and args["action"] == "info":
        if fault == "unknown-device":
            return {"model": "模拟 Android"}
        return {"serial": "SIM-01" if args["sessionId"] == "SIM-01-session" and fault != "other-device" else "SIM-02"}
    if tool == "appium_get_page_source":
        raw = xml(DETAIL, "SIM-WRONG" if fault == "mismatch" else "SIM-A001") if tapped else xml(ROW, "SIM-A001")
        if fault == "ambiguous" and not tapped:
            raw = raw.replace("</hierarchy>", raw.split("<hierarchy>")[1])
        return raw
    if tool == "appium_find_elements":
        expected = DETAIL if tapped else ROW
        return [{"element-6066-11e4-a52e-4f735466cecf": expected}] if args["selector"] == expected else []
    if tool == "appium_gesture" and args["elementUUID"] == ROW and args["action"] == "tap":
        return "ok"
    if tool == "appium_get_element_attribute" and tapped and args["elementUUID"] == DETAIL:
        return "SIM-WRONG" if fault == "mismatch" else "SIM-A001"
    raise ValueError("模拟设备不支持该操作")


def drive(request, fault=None):
    def call(body):
        reply = invoke("app-explore", body)
        if reply["status"] != "returned":
            raise ValueError(reply["reason"])
        return reply["result"]

    state = call(request)
    input_text = ""
    tapped = False
    calls = []
    reads = 0
    while state.get("next"):
        outgoing = state["next"]
        tool = outgoing["tool"].split("__")[-1]
        calls.append(tool)
        if tool == "appium_screenshot":
            name = "computer-detail.png" if tapped or input_text else "computer-list.png"
            receipt = dict(structuredContent={"path": str(Path(__file__).resolve().with_name(name))})
        elif (tool == "appium_get_element_attribute" and fault == "missing") or (
                tool == "appium_gesture" and fault == "permission"):
            receipt = dict(isError=True, content=[dict(type="text", text="模拟权限不足")])
        else:
            current_fault = "mismatch" if fault == "delayed" and reads == 0 else fault
            args = outgoing["arguments"]
            if state["step"] == 1 and request["plans"][0]["action"] == "input" and tool != "appium_mobile_device_info":
                if tool == "appium_set_value" and args["elementUUID"] == "input":
                    input_text = args["text"]
                    value = "ok"
                elif tool == "appium_get_page_source":
                    value = xml("input", input_text)
                elif tool == "appium_find_elements" and args["selector"] == "input":
                    value = [{"element-6066-11e4-a52e-4f735466cecf": "input"}]
                elif tool == "appium_get_element_attribute" and args["elementUUID"] == "input" and args["attribute"] == "text":
                    value = input_text
                else:
                    raise ValueError("模拟输入框不支持该操作")
            else:
                value = result_for(tool, args, tapped, current_fault)
            receipt = dict(content=[dict(type="text", text=value if isinstance(value, str) else json.dumps(value))])
            reads += (tool == "appium_get_element_attribute")
        tapped = tapped or (tool == "appium_gesture" and not receipt.get("isError"))
        state = call(dict(request, action="reply", attempt=state["attempt"], tool=outgoing["tool"],
                          token=outgoing["token"], receipt=receipt))
    return state, calls


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("empty_directory", type=Path)
    parser.add_argument("--fault", choices=["mismatch", "missing", "ambiguous", "permission", "delayed",
                                           "other-device", "unknown-device"])
    args = parser.parse_args()
    request = make_trial(args.empty_directory)
    if args.fault == "delayed":
        request["plans"][0]["timeout_s"] = 30
    result, calls = drive(request, args.fault)
    print(json.dumps(dict(result=result, calls=calls), ensure_ascii=False, indent=2))
