import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from p0.exploration import Exploration
from p0.replay import freeze, replay
from p0.review import ReviewStore
from p0.handoff_entry import install
from test_explore import CapturedDevice, draft_plan


class ReplayTest(unittest.TestCase):
    def build_trial(self, step_count=1, on_timeout="pending"):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        apk = self.root / "test.apk"
        apk.write_bytes(b"test fixture")
        pilot = dict(evidence_kind="live", serial="s", package="test.app", role="reviewer", data="QW2026",
                     start_state="draft", version="1", activity="Main", start_text="Chat",
                     apk=str(apk), apk_sha256=hashlib.sha256(apk.read_bytes()).hexdigest())
        (self.root / "pilot.json").write_text(json.dumps(pilot))
        case = dict(title="draft", role="reviewer", data={"id": "QW2026"}, preconditions="draft",
                    source="fixture", steps=[dict(action="tap draft", expected="QW2026",
                                                  data_refs=["id"], source="fixture") for _ in range(step_count)])
        reviews = ReviewStore(self.root)
        key = reviews.create(case)
        reviews.confirm_rules(key, 1)
        reviews.finalize(key, 1)
        handoff = dict(review_id=key, version=1, case=case,
                       pilot_sha256=hashlib.sha256((self.root / "pilot.json").read_bytes()).hexdigest())
        install(self.root, self.root / "publication", handoff, None)
        session = Exploration(self.root)
        session.select(key, 1)
        with patch("p0.exploration.observe", return_value=dict(pilot, texts=["Chat"])):
            session.prepare(True)
        session.device = CapturedDevice(["before", "QW2026"] * step_count)
        for _ in range(step_count):
            session.step(dict(draft_plan(), on_timeout=on_timeout))
        self.trace = session.report_path
        trace = json.loads(self.trace.read_bytes())
        trace.update(manifest_sha256=handoff["publication"]["manifest_sha256"], evidence_kind="live")
        for step in trace["steps"]:
            result = step["result"]
            result["artifact_sha256"] = {field: hashlib.sha256((self.trace.parent / result[field]).read_bytes()).hexdigest()
                                         for field in ("before", "evidence")}
        self.trace.write_text(json.dumps(trace), encoding="utf-8")
        self.note = ["Draft text matches the identifier after tapping the field."] * step_count

    def test_freeze_requires_original_evidence_and_engineering_review(self):
        self.build_trial()
        with self.assertRaises(ValueError):
            freeze(self.root, self.trace, [])
        trace = json.loads(self.trace.read_text(encoding="utf-8"))
        evidence = self.trace.parent / trace["steps"][0]["result"]["evidence"]
        evidence.write_bytes(evidence.read_bytes().replace(b"QW2026", b"WRONG"))
        with self.assertRaises(ValueError):
            freeze(self.root, self.trace, self.note)
        self.assertFalse((self.root / "frozen/fixed.py").exists())

    def test_same_script_reads_new_device_values_and_preserves_both_runs(self):
        self.build_trial()
        script = freeze(self.root, self.trace, self.note)
        with self.assertRaises(ValueError):
            freeze(self.root, self.trace, self.note)
        with self.assertRaises(ValueError):
            replay(self.root, False)
        scenes = ["Chat", "before", "QW2026", "Chat", "before", "FRESH",
                  "Chat", "before", "QW2026", "Chat", "before", "NO_NODE"]
        with self.simulated_transport(scenes):
            with self.assertRaisesRegex(ValueError, "正向"):
                replay(self.root, True, (1, "WRONG"))
            passed = replay(self.root, True)
            original = passed.read_bytes()
            failed = replay(self.root, True, (1, "WRONG"))
            detected = replay(self.root, True, (1, "WRONG"))
            missing = json.loads(replay(self.root, True, (1, "WRONG")).read_bytes())
        self.assertEqual(("pending", "inconclusive"), (missing["status"], missing["control_outcome"]))
        self.assertEqual("pending", missing["steps"][0]["result"]["status"])
        self.assertIsNone(missing["steps"][0]["result"]["actual"])
        positive, control = [json.loads(p.read_text(encoding="utf-8")) for p in [passed, failed]]
        self.assertNotEqual(passed.parent, failed.parent)
        self.assertEqual("passed", positive["status"])
        self.assertEqual(positive["script_sha256"], control["script_sha256"])
        self.assertEqual("pending", control["status"])
        self.assertEqual("FRESH", control["steps"][0]["result"]["actual"])
        self.assertEqual("inconclusive", control["control_outcome"])
        matching = json.loads(detected.read_text(encoding="utf-8"))
        self.assertEqual("detected", matching["control_outcome"])
        self.assertEqual(1, matching["failed_step"])
        target = matching["steps"][0]
        self.assertEqual("failed", matching["status"])
        self.assertEqual(matching["status"], target["result"]["status"])
        self.assertEqual(matching["reason"], target["result"]["reason"])
        self.assertEqual("pending", target["result"]["observation_status"])
        self.assertEqual("pending", target["plan"]["on_timeout"])
        self.assertEqual("WRONG", matching["steps"][0]["result"]["expected"])
        self.assertEqual("QW2026", matching["steps"][0]["result"]["actual"])
        self.assertEqual(passed, self.root / matching["positive_report"])
        self.assertEqual(original, passed.read_bytes())
        self.assertEqual(positive["script_sha256"], hashlib.sha256(script.read_bytes()).hexdigest())
        self.assertTrue((failed.parent / control["steps"][0]["result"]["evidence"]).is_file())
        for name in ("start.png", positive["steps"][0]["result"]["before"]):
            scene = passed.parent / name
            original_scene = scene.read_bytes()
            scene.unlink()
            with self.assertRaisesRegex(ValueError, "正向"):
                replay(self.root, True, (1, "WRONG"))
            scene.write_bytes(original_scene)
        step = positive["steps"][0]
        for field, value in [("before", step["result"]["evidence"]), ("object", {}), ("read_object", {})]:
            invalid = json.loads(original)
            invalid["steps"][0]["result"][field] = value
            passed.write_text(json.dumps(invalid), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "正向"):
                replay(self.root, True, (1, "WRONG"))
        passed.write_bytes(original)
        script.write_text("# modified", encoding="utf-8")
        with self.assertRaises(ValueError):
            replay(self.root, True)

    def simulated_transport(self, values):
        from types import SimpleNamespace
        digest = hashlib.sha256((self.root / "test.apk").read_bytes()).hexdigest()
        outputs = {"devices": b"List of devices attached\ns device\n",
                   "dumpsys window windows": b"mCurrentFocus=Window{123 test.app/Main}",
                   "dumpsys package test.app": b"versionName=1\n",
                   "pm path test.app": b"package:/x/base.apk\n",
                   "sha256sum /x/base.apk": digest.encode(),
                   "screencap -p": b"\x89PNG\r\n\x1a\nfixture"}
        live = CapturedDevice(values)
        def fixture_adb(args, **kwargs):
            cmd = " ".join(args[4:] if args[1] == "-s" else args[1:])
            data = live.snapshot() if cmd.startswith("cat ") else outputs.get(cmd, b"")
            if b'text="NO_NODE"' in data:
                data = b"<hierarchy/>"
            return SimpleNamespace(stdout=data, stderr=b"", returncode=0)
        return patch("subprocess.run", fixture_adb)

    def test_fault_before_control_step_keeps_original_failure_identity(self):
        self.build_trial(step_count=2, on_timeout="failed")
        freeze(self.root, self.trace, self.note)
        scenes = ["Chat", "before", "QW2026", "before", "QW2026",
                  "Chat", "before", "UNRELATED"]
        with self.simulated_transport(scenes):
            replay(self.root, True)
            path = replay(self.root, True, (2, "WRONG"))
        control = json.loads(path.read_bytes())
        self.assertEqual((1, "different-failure"), (control["failed_step"], control["control_outcome"]))
        self.assertEqual("UNRELATED", control["steps"][0]["result"]["actual"])
        self.assertEqual(1, len(control["steps"]))
