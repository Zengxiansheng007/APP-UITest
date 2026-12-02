"""Public request adapter for recording and reopening a computer-driven session."""
import base64
from hashlib import sha256
from pathlib import Path

from .computer import ComputerRecording, read


class SimulatedScreen:
    """Read observations from the fixture state reached by an actual recorded action."""
    def __init__(self, fixture):
        self.states = fixture["states"]
        self.state = fixture["start"]

    def capture(self):
        image = base64.b64decode(self.states[self.state]["png"], validate=True)
        if not image.startswith(b"\x89PNG\r\n\x1a\n"):
            raise ValueError("模拟页面缺少有效 PNG 画面")
        return image

    def observation(self):
        return self.states[self.state]["observation"]

    def tap(self, x, y):
        for target in self.states[self.state].get("targets", []):
            left, top, right, bottom = target["bounds"]
            if left <= x < right and top <= y < bottom:
                self.state = target["next"]
                return

    def input_text(self, text):
        transitions = self.states[self.state].get("inputs", {})
        if text not in transitions:
            raise ValueError("此模拟页面没有对应的输入操作")
        self.state = transitions[text]


def open_recording(request):
    root = Path(request["root"]).resolve()
    folder = (root / request["recording"]).resolve()
    if folder.parent != (root / "recordings").resolve() or not folder.name.startswith("computer-"):
        raise ValueError("请选择当前试点 recordings 下的电脑录制")
    meta = read(folder / "computer.json")
    if meta["pilot_sha256"] != sha256((root / "pilot.json").read_bytes()).hexdigest():
        raise ValueError("电脑录制与当前试点绑定不一致")
    return ComputerRecording.open(folder)


def run(request):
    root = Path(request["root"]).resolve()
    if request["action"] == "open":
        recording = open_recording(request)
    elif request["action"] == "record":
        kind = request.get("evidence_kind")
        pilot = read(root / "pilot.json")
        if kind not in ("simulated", "live") or kind != pilot.get("evidence_kind", "live"):
            raise ValueError("录制必须使用已绑定试点的证据类型")
        events = request["events"]
        if not isinstance(events, list) or not events:
            raise ValueError("请提供要录制的电脑操作")
        screen = SimulatedScreen(request["simulation"]) if kind == "simulated" else None
        recording = ComputerRecording.start(root, screen)
        try:
            for event in events:
                if event["kind"] == "tap":
                    recording.tap(event["x"], event["y"])
                elif event["kind"] == "input":
                    recording.input_text(event["value"])
                elif event["kind"] == "missing":
                    recording.missing(event["value"])
                else:
                    raise ValueError("未知的电脑录制动作")
        finally:
            recording.stop()
    else:
        raise ValueError("请选择 record 或 open")
    meta = read(recording.folder / "computer.json")
    return dict(recording=recording.folder.relative_to(root).as_posix(), event_count=meta["event_count"],
                started=meta["started"], stopped=meta["stopped"], evidence_kind=meta["pilot"].get("evidence_kind", "live"))
