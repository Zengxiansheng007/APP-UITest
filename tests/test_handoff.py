import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from p0 import finger, handoff
from p0.computer import ComputerRecording
from p0.review import ReviewStore
from test_computer import Screen


class PilotComparison(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.pilot = self.root / "pilot.json"
        self.pilot.write_text(json.dumps(dict(serial="D1", goal="查编号", role="操作员",
                                               start_state="列表", data="A001")), encoding="utf-8")
        self.rec = ComputerRecording.start(self.root, Screen())
        self.rec.input_text("A001")
        self.rec.stop()
        self.rec.transcribe({1: dict(action="查询", expected="显示 A001")})
        with patch("p0.finger.adb", return_value=b"\x89PNG\r\n\x1a\nframe"):
            self.phone = finger.stop(finger.start(self.root))
        frame = finger.reopen(self.phone)["frames"][0]["file"]
        self.annotation = dict(action="查询", input="A001", expected="显示第一条", frames=[frame])
        finger.annotate(self.phone, [self.annotation])

    def test_compare_both_recordings_and_review_selected_version(self):
        report = handoff.compare(self.root, self.rec.folder, self.phone)
        self.assertEqual(report["rows"][0]["differences"], ["expected"])
        with self.assertRaisesRegex(ValueError, "差异"):
            handoff.begin_review(self.root, self.rec.folder, self.phone, "computer", {})
        record = handoff.begin_review(self.root, self.rec.folder, self.phone, "computer",
                                      {1: "编号必须与查询一致"})
        key = record["id"]
        store = ReviewStore(self.root)
        with self.assertRaisesRegex(ValueError, "尚未定稿"):
            handoff.publish(self.root, key, 1)
        store.confirm_rules(key, 1)
        store.finalize(key, 1)
        packet = handoff.publish(self.root, key, 1)
        self.assertEqual(packet["case"]["steps"][0]["expected"], "显示 A001")
        self.assertEqual(packet["review_id"], key)
        self.assertEqual(set(packet["sources"]), {"computer", "finger"})
        self.assertEqual(handoff.publish(self.root, key, 1), packet)
        self.assertEqual(json.loads((self.root / "handoff.json").read_text(encoding="utf-8")), packet)

    def test_removed_source_or_different_binding_prevents_review(self):
        frame = self.phone / self.annotation["frames"][0]
        frame.unlink()
        with self.assertRaisesRegex(ValueError, "补录"):
            handoff.begin_review(self.root, self.rec.folder, self.phone, "computer", {1: "确认编号"})
        self.pilot.write_text("{}", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "绑定"):
            handoff.compare(self.root, self.rec.folder, self.phone)

    def test_handwritten_or_changed_final_cannot_be_substituted(self):
        record = handoff.begin_review(self.root, self.rec.folder, self.phone, "finger", {1: "核对列表规则"})
        store = ReviewStore(self.root)
        case = record["case"]
        case["steps"][0]["action"] = "不同的业务"
        for key, version in [(store.create(case), 1), (store.revise(record["id"], 1, case)["id"], 2)]:
            store.confirm_rules(key, version)
            store.finalize(key, version)
            with self.assertRaises(ValueError):
                handoff.publish(self.root, key, version)
        self.assertFalse((self.root / "handoff.json").exists())

    def test_workbench_loads_both_sources_and_shows_differing_expectations(self):
        import tkinter as tk
        from tkinter import ttk
        from p0.handoff_ui import mount
        from test_review_ui import click, descendants
        try:
            app = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(str(exc))
        self.addCleanup(app.destroy)
        app.withdraw()
        panel = mount(app, self.root)
        selectors = [w for w in descendants(panel) if isinstance(w, ttk.Combobox)]
        for selector in selectors[:2]:
            selector.current(0)
        click(panel, "逐项对照")
        output = next(w for w in descendants(panel) if isinstance(w, tk.Text))
        self.assertIn("显示 A001", output.get("1.0", "end"))
        self.assertIn("显示第一条", output.get("1.0", "end"))

    def test_source_byte_change_blocks_publication(self):
        key = handoff.begin_review(self.root, self.rec.folder, self.phone, "computer", {1:"编号"})["id"]
        store = ReviewStore(self.root)
        store.confirm_rules(key, 1)
        store.finalize(key, 1)
        (self.phone / self.annotation["frames"][0]).write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "重新对照"):
            handoff.publish(self.root, key, 1)

    def test_stale_packet_can_be_replaced_only_after_new_source_review(self):
        def compare_and_review():
            row = handoff.begin_review(self.root, self.rec.folder, self.phone, "computer", {1:"按新规则"})
            key = row["id"]
            store.confirm_rules(key, 1)
            store.finalize(key, 1)
            return key
        store = ReviewStore(self.root)
        first = compare_and_review()
        handoff.publish(self.root, first, 1)
        old_bytes = (self.root / "handoff.json").read_bytes()
        revised = store.get(first)["case"]
        revised["steps"][0]["expected"] = "显示唯一编号 A001"
        store.revise(first, 1, revised)
        self.rec.transcribe({1:dict(expected="显示唯一编号 A001")})
        with self.assertRaisesRegex(ValueError, "业务修订"):
            handoff.publish(self.root, first, 1)
        second = compare_and_review()
        packet = handoff.publish(self.root, second, 1)
        self.assertEqual(revised, packet["case"])
        old_source = json.loads(old_bytes)["sources"]["computer"]
        new_source = packet["sources"]["computer"]
        self.assertNotEqual(old_source["path"], new_source["path"])
        for source in (old_source, new_source):
            self.assertEqual(handoff.digest((self.root / source["path"]).read_bytes()), source["sha256"])
        self.assertEqual(old_bytes, next((self.root / "handoff-history").glob("*.json")).read_bytes())
        self.assertEqual(second, json.loads((self.root / "handoff.json").read_bytes())["review_id"])

    def test_publication_reopens_exact_reviewed_files_after_new_transcriptions(self):
        case = handoff.begin_review(self.root, self.rec.folder, self.phone, "finger", {1:"原确认"})
        self.rec.transcribe({1:dict(expected="另一预期")})
        finger.annotate(self.phone, [dict(self.annotation, expected="另一预期")])
        current = handoff.compare(self.root, self.rec.folder, self.phone)
        self.assertEqual(current["rows"][0]["computer"]["expected"], "另一预期")
        self.assertEqual(current["rows"][0]["finger"]["expected"], "另一预期")
        store = ReviewStore(self.root)
        store.confirm_rules(case["id"], 1)
        store.finalize(case["id"], 1)
        released = handoff.publish(self.root, case["id"], 1)
        self.assertEqual(released["case"]["steps"][0]["expected"], "显示第一条")
        for mode in handoff.MODES:
            self.assertNotEqual(current["sources"][mode]["path"], released["sources"][mode]["path"])
