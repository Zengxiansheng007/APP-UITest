from pathlib import Path
import tempfile
import unittest

from examples import computer_simulation, prepare_simulation
from examples.pilot_simulation import Pilot
from p0.public import invoke
from p0.record_entry import decoder


class PublicInputCandidate(unittest.TestCase):
    def test_named_public_value_and_two_key_functional_projection(self):
        with tempfile.TemporaryDirectory(dir=".") as tmp:
            trial = Pilot(Path(tmp) / "pilot", decoder({}))
            prepare = prepare_simulation.make_request(trial.root)
            prepare["pilot"]["data"] = prepare["context"]["data"] = "公开编号 01"
            prepare["pilot"]["success"] = "输入框显示 01"
            trial.call("app-prepare", **prepare)
            pc = computer_simulation.make_request(trial.root)
            pc["simulation"]["states"]["list"]["inputs"] = {"01": "list"}
            pc["events"] = [dict(kind="input", value="01")]
            recording = trial.call("app-record", **pc)["recording"]
            author = dict(action="transcribe", branch="android-appium")
            computer = trial.call("test-case-authoring", **author, mode="computer", recording=recording)
            hand = trial.capture_finger(two_goals=True, typed="public-keys")
            def observation(event, frame, key, bounds, point, before):
                return dict(event_id=event, frame=frame, control="keyboard-key", label=key, bounds=bounds,
                            observed_xy=point, typed_input=dict(before_frame=frame-1, after_frame=frame+2,
                            before_text=before, after_text=before+key, field="ORDER ID",
                            data_ref="试点数据", public_test_data=True))
            first = observation("T0002", 14, "0", [4,20,156,56], [55,38], "")
            second = observation("T0003", 68, "1", [4,104,156,164], [80,133], "0")
            phone = dict(**author, mode="finger", video=hand["video"], touch=hand["touch"],
                         anchors=[dict(event_id="T0001", frame=5), dict(event_id="T0004", frame=109)])
            def submit(*keys):
                return invoke("test-case-authoring", dict(root=str(trial.root), **phone, observations=list(keys)))
            for wrong in ("公", "1", "X"):
                incorrect = dict(first, label=wrong, typed_input=dict(first["typed_input"], after_text=wrong))
                self.assertEqual(submit(incorrect, second)["status"], "invalid")
            response = trial.call("test-case-authoring", **phone, observations=[first, second])
            candidate, = response["candidates"]
            self.assertEqual([step["input"] for step in candidate["steps"]], ["0", "1"])
            case = candidate["functional_case"]
            step, = case["steps"]
            self.assertIn("输入 01", step["action"])
            self.assertEqual(case["data"][step["data_refs"][0]], "01")
            for event in ("T0002", "T0003"):
                self.assertIn(event, step["source"])
            import tkinter as tk
            from tkinter import ttk
            from unittest.mock import patch
            from p0.handoff_ui import mount
            from test_review_ui import click, descendants
            window = tk.Tk()
            self.addCleanup(window.destroy)
            window.withdraw()
            pane = mount(window, trial.root)
            boxes = [w for w in descendants(pane) if isinstance(w, ttk.Combobox)]
            for box, file in zip(boxes, [computer["candidate_path"], response["candidate_paths"][0]]):
                box.set(Path(file).relative_to(trial.root / "recordings").as_posix())
            with patch("tkinter.messagebox.showerror", side_effect=AssertionError):
                click(pane, "逐项对照")
            shown = next(w for w in descendants(pane) if isinstance(w, tk.Text)).get("1.0", "end")
            self.assertIn(step["action"], shown)
            self.assertNotIn("步骤 2", shown)
            from p0.finger_ui import show_transcription
            transcription = show_transcription(window, response)
            tabs = next(w for w in descendants(transcription) if isinstance(w, ttk.Notebook))
            first_tab, raw_tab = tabs.tabs()
            self.assertEqual(tabs.select(), first_tab)
            full_view = tabs.nametowidget(first_tab).get("1.0", "end")
            self.assertIn(step["action"], full_view)
            self.assertIn(case["role"], full_view)
            for stale in set(candidate["questions"]) - set(candidate["functional_questions"]):
                self.assertNotIn(stale, full_view)
            tabs.select(raw_tab)
            raw_text = next(w for w in descendants(tabs.nametowidget(raw_tab)) if isinstance(w, tk.Text))
            self.assertIn(candidate["steps"][0]["action"], raw_text.get("1.0", "end"))
            report = trial.call("app-handoff", action="compare", functional_view=True,
                                finger_candidate=response["candidate_paths"][0], computer_candidate=computer["candidate_path"])
            row, = report["rows"]
            self.assertEqual(row["finger"]["input"], "01")
            self.assertEqual(len(row["finger"]["input_evidence"]), 6)
            request = dict(functional_view=True, selected="finger", decisions={"1": "模拟核对完整录入值"},
                           finger_candidate=response["candidate_paths"][0], computer_candidate=computer["candidate_path"],
                           step_rules={"computer": [dict(step=1, expected="输入框显示 01", source="模拟公开输入规则")]})
            import json
            from p0.review import ReviewStore
            rule_entry = next(w for w in descendants(pane) if isinstance(w, ttk.Entry)
                             and not isinstance(w, ttk.Combobox))
            rule_entry.insert(0, json.dumps(request["step_rules"]))
            with patch("tkinter.messagebox.showerror", side_effect=AssertionError):
                click(pane, "逐项对照")
                notes = [w for w in descendants(pane) if isinstance(w, tk.Text)][1]
                notes.delete("1.0", "end")
                notes.insert("1.0", json.dumps(request["decisions"]))
                boxes[3].current(1)
                click(pane, "将选定候选送评")
            draft, = ReviewStore(trial.root).versions()
            identity = dict(id=draft["id"], version=draft["version"])
            trial.review(identity)
            published = trial.call("app-handoff", action="publish", **identity,
                                   asset_root=str(trial.root / "assets"), branch=["组","产品","系统","模块","输入"])
            self.assertEqual(published["case"], case)
            changed = dict(second, typed_input=dict(second["typed_input"], field="其他"))
            separate = submit(first, changed)["result"]["candidates"][0]
            self.assertEqual(len(separate.get("functional_case", separate["case"])["steps"]), 2)
