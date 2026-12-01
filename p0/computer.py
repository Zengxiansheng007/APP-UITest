"""Computer-driven Android recording with per-event local evidence."""
from datetime import datetime, timezone
import hashlib
import json
import os
import re
from pathlib import Path
from tempfile import NamedTemporaryFile
import time
from uuid import uuid4

from .device import adb, encode_input_text


def now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write(path, data):
    with NamedTemporaryFile("w", dir=path.parent, encoding="utf-8", delete=False) as stream:
        temp = Path(stream.name)
        json.dump(data, stream, ensure_ascii=False, indent=2)
    try:
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def content_id(value):
    raw = json.dumps(value, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:20]  # Keep revision names usable inside Windows package temp paths.


def candidate_file(folder, name=None):
    if name is None:
        pointer = folder / "current-transcription.json"
        name = read(pointer)["file"] if pointer.exists() else "candidate.json"
    if not isinstance(name, str) or not re.fullmatch(r"candidate(?:-v[0-9a-f]{20,64})?\.json", name):
        raise ValueError("候选修订引用无效")
    file = folder / name
    if file.resolve() != file.absolute():
        raise ValueError("候选必须来自所选录制目录")
    return file


def save_candidate(path, value, *, set_current=False):
    """Preserve the original and return a stable path for every changed transcription."""
    if path.exists() and read(path) != value:
        path = path.with_stem(f"{path.stem}-v{content_id(value)}")
    if not path.exists():
        write(path, value)
    elif read(path) != value:
        raise ValueError("候选修订文件内容与摘要不符")
    if set_current:
        write(path.parent / "current-transcription.json", {"file":path.name})
    return path


class AdbScreen:
    def __init__(self, serial):
        self.serial = serial

    def capture(self):
        data = adb("-s", self.serial, "exec-out", "screencap", "-p")
        if not data.startswith(b"\x89PNG\r\n\x1a\n"):
            raise ValueError("设备没有返回 PNG 画面")
        return data

    def tap(self, x, y):
        adb("-s", self.serial, "shell", "input", "tap", str(x), str(y))

    def input_text(self, text):
        adb("-s", self.serial, "shell", "input", "text", encode_input_text(text))


class ComputerRecording:
    def __init__(self, folder, screen=None):
        self.folder = Path(folder)
        self.screen = screen

    @classmethod
    def start(cls, root, screen=None):
        raw = (Path(root) / "pilot.json").read_bytes()
        pilot = json.loads(raw)
        if pilot.get("evidence_kind") == "simulated" and screen is None:
            raise ValueError("模拟试点需要通过 app-record 提供模拟画面")
        folder = Path(root) / "recordings" / ("computer-" + uuid4().hex)
        folder.mkdir(parents=True)
        write(folder / "computer.json", dict(pilot=pilot, started=now(), stopped=None, event_count=0,
                                             pilot_sha256=hashlib.sha256(raw).hexdigest()))
        return cls(folder, screen or AdbScreen(pilot["serial"]))

    @classmethod
    def open(cls, folder):
        read(Path(folder) / "computer.json")
        return cls(folder)

    def _record(self, kind, value, send):
        meta_path = self.folder / "computer.json"
        meta = read(meta_path)
        if self.screen is None or meta["stopped"]:
            raise ValueError("请先开始新的录制")
        i = meta["event_count"] + 1
        meta["event_count"] = i
        write(meta_path, meta)
        stem = f"event-{i:04d}"
        path = self.folder / (stem + ".json")
        event = dict(kind=kind, value=value, started=now(), before="", after="", status="pending")
        write(path, event)
        try:
            if send is not None:
                for phase in ("before", "after"):
                    if phase == "after":
                        send()
                        event["sent"] = now()
                        write(path, event)
                        time.sleep(0.25)
                    frame = self.folder / f"{stem}-{phase}.png"
                    frame.write_bytes(self.screen.capture())
                    event[phase] = frame.name
                    if hasattr(self.screen, "observation"):
                        event["observed_" + phase] = self.screen.observation()
                    write(path, event)
                event["status"] = "sent"
            else:
                event["status"] = "missing"
        except Exception as exc:
            event["status"] = "interrupted"
            event["error"] = str(exc)
            raise
        finally:
            event["finished"] = now()
            write(path, event)
        return path

    def tap(self, x, y):
        if type(x) is not int or type(y) is not int or min(x, y) < 0:
            raise ValueError("请使用设备画面中的整数坐标")
        return self._record("tap", [x, y], lambda: self.screen.tap(x, y))

    def input_text(self, text):
        if not isinstance(text, str) or not text:
            raise ValueError("请填写输入值")
        return self._record("input", text, lambda: self.screen.input_text(text))

    def missing(self, description):
        return self._record("missing", description, None)

    def stop(self):
        path = self.folder / "computer.json"
        meta = read(path)
        if not meta["stopped"]:
            meta["stopped"] = now()
            write(path, meta)
        self.screen = None

    def transcribe(self, annotations=None):
        from .publication import publication_lock
        with publication_lock(self.folder):
            return self._transcribe(annotations)

    def _transcribe(self, annotations):
        meta = read(self.folder / "computer.json")
        if not meta["stopped"]:
            raise ValueError("请先停止并保存录制")
        paths = [self.folder / f"event-{i:04d}.json" for i in range(1, meta["event_count"] + 1)]
        if not paths:
            raise ValueError("本次未录到关键操作，请补录")
        notes_path = self.folder / "annotations.json"
        original_notes = read(notes_path) if notes_path.exists() else {}
        latest = self.folder / "annotations-latest.json"
        notes = read(latest) if latest.exists() else dict(original_notes)
        if annotations:
            for index, fields in annotations.items():
                if not 1 <= int(index) <= len(paths):
                    raise ValueError("步骤序号超出本次录制范围")
                notes[str(index)] = {**notes.get(str(index), {}), **fields}
        steps, case_steps = [], []
        pilot = meta["pilot"]
        data = {"试点数据": pilot["data"]}
        for index, path in enumerate(paths, 1):
            event = read(path) if path.is_file() else dict(status="missing", kind="missing", value="事件文件缺失")
            kind, value = event["kind"], event["value"]
            note = notes.get(str(index), {})
            default = f"点按画面坐标 {value}" if kind == "tap" else (
                f"输入 {value}" if kind == "input" else str(value))
            action = note.get("action", "").strip() or default
            expected = note.get("expected", "").strip()
            gap = ""
            if event["status"] != "sent" or not all(
                event.get(key) == f"{path.stem}-{key}.png" and (self.folder / event[key]).is_file()
                for key in ("before", "after")
            ):
                gap = "请补录该段关键操作或缺失画面"
            elif not expected:
                gap = "请澄清本步业务成功条件"
            source = path.relative_to(self.folder.parent.parent).as_posix()
            entry = dict(action=action, input=value if kind == "input" else "",
                         expected=expected, source=source, gap=gap)
            steps.append(entry)
            refs = []
            if kind == "input":
                key = f"步骤{index}输入"
                data[key] = value
                refs.append(key)
            case_steps.append(dict(action=action, expected=expected, source=source, data_refs=refs))
        case = dict(title=pilot["goal"], role=pilot["role"], preconditions=pilot["start_state"],
                    source=f"recordings/{self.folder.name}/computer.json", data=data, steps=case_steps)
        result = dict(mode="computer", evidence_kind=pilot.get("evidence_kind", "live"),
                      pilot_sha256=meta["pilot_sha256"], case=case, steps=steps)
        canonical = self.folder / "candidate.json"
        if notes != original_notes:
            if canonical.exists():
                notes_path = self.folder / f"annotations-v{content_id(notes)}.json"
                result["annotations_file"] = notes_path.name
            if notes_path.exists() and read(notes_path) != notes:
                raise ValueError("注释修订摘要冲突，请核对已有候选")
            if not notes_path.exists():
                write(notes_path, notes)
        target = save_candidate(canonical, result, set_current=True)
        if annotations:
            write(latest, notes)
        return dict(result, candidate_path=str(target.resolve()))
