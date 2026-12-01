"""Run the Android pilot with synthetic inputs through the same public entries as the workbench."""
import argparse
import json
from pathlib import Path

from examples import computer_simulation, handset_media, prepare_simulation
from p0.public import invoke


def save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")


class Pilot:
    def __init__(self, root, ffmpeg):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=False)
        self.receipts = self.root / "receipts"
        self.receipts.mkdir()
        self.ffmpeg = ffmpeg
        self.number = 0

    def call(self, name, **request):
        request.setdefault("root", str(self.root))
        self.number += 1
        response = invoke(name, request)
        save(self.receipts / f"{self.number:02d}-{name}.json", response)
        if response["status"] != "returned":
            raise ValueError(f"{name}: {response}")
        return response["result"]

    def capture(self):
        prepared = self.call("app-prepare", **prepare_simulation.make_request(self.root))
        if prepared["status"] != "ready":
            raise ValueError(prepared["differences"])
        computer = self.call("app-record", **computer_simulation.make_request(self.root))
        self.call("app-record", mode="computer", action="open", recording=computer["recording"])
        candidate = self.call("test-case-authoring", action="transcribe", branch="android-appium",
                              mode="computer", recording=computer["recording"], annotations={
                                  "1": {"action": "点按 SIM-A001 订单行", "expected": "详情显示 SIM-A001"}})
        finger = self.capture_finger(core=True)
        return computer, candidate, finger

    def capture_finger(self, **scenario):
        source = self.root / "simulation-inputs"
        video = handset_media.generate(source, self.ffmpeg, **scenario)
        finger = self.call("app-record", mode="finger", evidence_kind="simulated", ffmpeg=self.ffmpeg,
                           simulation=dict(video=str(video), getevent=str(source / "getevent.txt"),
                                           start_device_ms=10000, duration_ms=4600, orientation=0,
                                           display_size=[160,240], x_range=[0,1590], y_range=[0,2390]))
        if finger["state"] != "complete":
            raise ValueError(finger["reason"])
        return finger

    def two_goals(self):
        prepare = prepare_simulation.make_request(self.root)
        prepare["pilot"]["goals"] = [
            dict(goal="查找订单", through_control="search", success="出现 SIM-A001 订单行", output="匹配订单行"),
            dict(goal="读取订单详情", through_control="order", success="详情显示 SIM-A001", previous_output="匹配订单行"),
        ]
        if self.call("app-prepare", **prepare)["status"] != "ready":
            raise ValueError("模拟起点未就绪")
        finger = self.capture_finger(two_goals=True)
        candidates = self.call("test-case-authoring", mode="finger", action="transcribe", branch="android-appium",
                               video=finger["video"], touch=finger["touch"], ffmpeg=self.ffmpeg)
        first, second = candidates["candidates"]
        if ([step["event_ids"] for step in first["steps"]] != [["T0002"]]
                or [step["event_ids"] for step in second["steps"]] != [["T0003"]]
                or "candidate-01.json#output" not in second["case"]["preconditions"]):
            raise ValueError("模拟独立目标或前置引用核对失败")
        return candidates["candidate_paths"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", help="A new directory for one isolated attempt")
    parser.add_argument("--ffmpeg", default="ffmpeg")
    parser.add_argument("--two-goals", action="store_true", help="Record a separate two-goal simulation")
    args = parser.parse_args()
    trial = Pilot(args.root, args.ffmpeg)
    if args.two_goals:
        print(json.dumps(trial.two_goals(), ensure_ascii=False, indent=2))
        return
    computer, _, finger = trial.capture()
    print(json.dumps(dict(computer=computer["recording"], video=finger["video"], touch=finger["touch"]),
                     ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
