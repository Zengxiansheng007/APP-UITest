"""PC-side frame recording for gestures performed directly on a bound phone."""
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from threading import Event, Thread
from uuid import uuid4
import hashlib
import json
import time

from .device import adb
from .computer import save_candidate
from .publication import publication_lock


def write_json(path, value):
    temporary = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
    try:
        temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


@dataclass
class Session:
    path: Path
    manifest: dict
    interval: float
    origin: float = field(default_factory=time.monotonic)
    ending: Event = field(default_factory=Event)
    worker: Thread | None = None

    def save(self):
        write_json(self.path / "recording.json", self.manifest)

    def capture(self):
        elapsed = round((time.monotonic() - self.origin) * 1000)
        image = adb("-s", self.manifest["serial"], "exec-out", "screencap", "-p", timeout=10)
        if not image.startswith(b"\x89PNG\r\n\x1a\n"):
            raise ValueError("未取得有效 PNG 画面，请检查设备后补录")
        frames = self.manifest["frames"]
        name = f"{self.path.name}-{len(frames):06d}.png"
        (self.path / name).write_bytes(image)
        frames.append(dict(file=name, elapsed_ms=elapsed))
        self.save()

    def sample(self):
        try:
            while not self.ending.wait(self.interval):
                self.capture()
            self.capture()  # Include the final state even on a short demonstration.
        except (OSError, RuntimeError, ValueError) as exc:
            self.manifest["error"] = str(exc)
        finally:
            self.manifest["state"] = "interrupted" if self.manifest.get("error") else "stopped"
            self.save()


def start(root, interval=0.4):
    root = Path(root)
    if interval <= 0:
        raise ValueError("采样间隔必须为正")
    binding = (root / "pilot.json").read_bytes()
    pilot = json.loads(binding)
    path = root / "recordings" / ("finger-" + uuid4().hex)
    manifest = dict(mode="finger", serial=pilot["serial"], pilot_sha256=hashlib.sha256(binding).hexdigest(),
                    title=pilot["goal"], role=pilot["role"], preconditions=pilot["start_state"],
                    started=datetime.now(timezone.utc).isoformat(), state="recording", frames=[])
    path.mkdir(parents=True)
    session = Session(path, manifest, interval)
    try:
        session.capture()
    except (OSError, RuntimeError, ValueError) as exc:
        manifest.update(state="interrupted", error=str(exc))
        session.save()
        raise
    session.worker = Thread(target=session.sample, daemon=True)
    session.worker.start()
    return session


def stop(session):
    session.ending.set()
    session.worker.join()
    if session.manifest.get("error"):
        raise RuntimeError("部分画面采集失败，已保留录制：" + session.manifest["error"])
    return session.path


def reopen(path):
    path = Path(path)
    manifest = json.loads((path / "recording.json").read_text(encoding="utf-8"))
    if manifest.get("mode") != "finger":
        raise ValueError("请选择工作台保存的手指录制")
    for index, frame in enumerate(manifest["frames"]):
        name = frame["file"]
        if name != f"{path.name}-{index:06d}.png" or not (path / name).is_file():
            raise ValueError(f"本次录制的画面缺失或来源无效：{name}")
    return manifest


def annotate(path, annotations):
    path = Path(path)
    manifest = reopen(path)
    sources = {frame["file"]: frame["elapsed_ms"] for frame in manifest["frames"]}
    steps, case_steps, data, questions = [], [], {}, []
    if not annotations:
        raise ValueError("请先核对并添加至少一步")
    for n, item in enumerate(annotations, 1):
        files = item.get("frames", [])
        if any(name not in sources for name in files):
            raise ValueError(f"第 {n} 步引用了本次录制之外的画面")
        source = "、".join(f"recordings/{path.name}/{name} @ {sources[name]}ms" for name in files)
        gap = bool(item.get("gap") or not files)
        expected = item.get("expected", "").strip()
        action = item.get("action", "").strip()
        if not action:
            raise ValueError(f"请填写第 {n} 步需核对的业务动作")
        value = item.get("input", "").strip()
        if gap:
            questions.append(f"第 {n} 步关键动作缺少依据，请补录对应片段")
        if not expected:
            questions.append(f"第 {n} 步成功条件待澄清")
        steps.append(dict(action=action, input=value, expected=expected, source=source, gap=gap, frames=files))
        refs = []
        if value:
            key = f"步骤{n}输入"
            data[key] = value
            refs.append(key)
        case_steps.append(dict(action=action, expected=expected, source=source, data_refs=refs))
    case = dict(title=manifest["title"], role=manifest["role"], preconditions=manifest["preconditions"],
                data=data, source=f"recordings/{path.name}/recording.json", steps=case_steps)
    candidate = dict(mode="finger", pilot_sha256=manifest["pilot_sha256"], case=case,
                     steps=steps, questions=questions)
    with publication_lock(path):
        save_candidate(path / "candidate.json", candidate, set_current=True)
    return candidate
