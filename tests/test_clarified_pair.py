import hashlib
from pathlib import Path
import tempfile
import unittest

from examples import computer_simulation, prepare_simulation
from examples.pilot_simulation import Pilot
from examples.explore_simulation import make_begin, drive
from p0.public import invoke
from p0.record_entry import decoder


class ClarifiedPair(unittest.TestCase):
    def test_two_keys_preserve_each_character_and_resulting_field(self):
        with tempfile.TemporaryDirectory(dir=".") as tmp:
            trial = Pilot(Path(tmp) / "pilot", decoder({}))
            trial.call("app-prepare", **prepare_simulation.make_request(trial.root))
            pc = computer_simulation.make_request(trial.root)
            pc["simulation"]["states"]["list"]["inputs"] = {"0":"list", "1":"list"}
            pc["events"] = [dict(kind="input", value=key) for key in "01"]
            recording = trial.call("app-record", **pc)["recording"]
            author = dict(action="transcribe", branch="android-appium")
            computer = trial.call("test-case-authoring", **author, mode="computer", recording=recording)
            hand = trial.capture_finger(two_goals=True, typed="keys")
            def key(event, frame, label, bounds, point, before):
                return dict(control="keyboard-key", event_id=event, frame=frame, label=label,
                            bounds=bounds, observed_xy=point, typed_input=dict(
                                before_frame=frame-1, before_text=before, after_frame=frame+2,
                                after_text=before+label, data_ref="试点数据", public_test_data=True, field="ORDER ID"))
            finger = trial.call("test-case-authoring", **author, mode="finger", video=hand["video"], touch=hand["touch"],
                        anchors=[dict(event_id="T0001", frame=5),dict(event_id="T0004", frame=109)],
                        observations=[key("T0002", 14, "0", [4,20,156,56], [55,38], "SIM-A0"),
                                      key("T0003", 68, "1", [4,104,156,164], [80,133], "SIM-A00")])
            report = trial.call("app-handoff", action="compare", finger_candidate=finger["candidate_paths"][0],
                                computer_candidate=computer["candidate_path"])
            rows = report["rows"]
            self.assertEqual([row["finger"]["input"] for row in rows], ["0","1"])
            self.assertEqual([row["finger"]["input_after"] for row in rows], ["SIM-A00","SIM-A001"])
            self.assertTrue(all("input" not in row["differences"] for row in rows))
            self.assertEqual([row["finger"]["business_data"] for row in rows], [{"步骤1输入":"0"},{"步骤2输入":"1"}])

    def test_multistep_input_rules_and_immutable_sources(self):
        with tempfile.TemporaryDirectory(dir=".") as tmp:
            trial = Pilot(Path(tmp) / "pilot", decoder({}))
            trial.call("app-prepare", **prepare_simulation.make_request(trial.root))
            pc = computer_simulation.make_request(trial.root)
            pc["simulation"]["states"]["list"]["inputs"] = {"SIM-A001":"list"}
            pc["events"].insert(0, dict(kind="input", value="SIM-A001"))
            recording = trial.call("app-record", **pc)["recording"]
            author = dict(action="transcribe", branch="android-appium")
            computer = dict(author, mode="computer", recording=recording,
                            annotations={"2":{"expected":"详情显示 SIM-A001"}})
            first_pc = trial.call("test-case-authoring", **computer)
            hand = trial.capture_finger(two_goals=True, typed=True)
            phone = dict(author, mode="finger", video=hand["video"], touch=hand["touch"],
                         anchors=[dict(event_id="T0001", frame=5), dict(event_id="T0004", frame=109)],
                         observations=[dict(event_id="T0002", control="ime-commit", label="SIM-A001",
                                            frame=14, bounds=[4,20,156,56], observed_xy=[55,38]),
                                       dict(event_id="T0003", control="order", label="SIM-A001",
                                            frame=68, bounds=[4,104,156,164], observed_xy=[80,133])])
            original = trial.call("test-case-authoring", **phone)["candidate_paths"][0]
            typed = dict(data_ref="试点数据", before_frame=13, before_text="",
                         after_frame=16, after_text="SIM-A001", field="ORDER ID", public_test_data=True)
            obs = phone["observations"]
            bad = dict(phone, observations=[obs[0],dict(obs[1], typed_input=typed)])
            def call(name, **req):
                return invoke(name, dict(root=str(trial.root), **req))
            self.assertEqual(call("test-case-authoring", **bad)["status"], "invalid")
            for conflict in ({"after_frame": 68}, {"after_text": "WRONG"}, {"public_test_data": False}):
                bad = dict(phone, observations=[dict(obs[0], typed_input=dict(typed, **conflict)), obs[1]])
                self.assertEqual(call("test-case-authoring", **bad)["status"], "invalid")
            pc_file = Path(first_pc["candidate_path"])
            protected = [pc_file, pc_file.with_name("annotations.json"), Path(original), Path(hand["video"]), Path(hand["touch"])]
            def hashes():
                return [hashlib.sha256(path.read_bytes()).hexdigest() for path in protected]
            original_hashes = hashes()
            new = trial.call("test-case-authoring", **dict(phone, observations=[dict(obs[0], typed_input=typed),obs[1]]))
            newer = new["candidate_paths"][0]
            self.assertNotEqual(original, newer)
            selection = dict(computer_candidate=str(pc_file), finger_candidate=newer)
            rule = dict(step=1, expected="输入框显示 SIM-A001", source="模拟业务澄清记录 Q1")
            rule["signal"] = dict(attribute="text", data_ref="步骤1输入")
            detail = dict(step=2, expected="详情显示 SIM-A001", source="模拟业务澄清记录 Q2",
                          signal=dict(attribute="text", value="SIM-A001"))
            rules = dict(computer=[rule, detail], finger=[dict(rule, signal=dict(attribute="text", data_ref="试点数据")), detail])
            review = dict(action="begin_review", selected="finger", decisions={"1":"按键录入编号","2":"选择订单"}, **selection)
            self.assertEqual(call("app-handoff", **review)["status"], "invalid")
            report = trial.call("app-handoff", action="compare", step_rules=rules, **selection)
            self.assertNotIn("input", report["rows"][0]["differences"])
            self.assertEqual(report["rows"][0]["finger"]["input"], "SIM-A001")
            self.assertEqual(report["rows"][1]["finger"]["input"], "")
            result = trial.call("app-handoff", step_rules=rules, **review)
            ident = dict(id=result["id"], version=1)
            trial.review(ident)
            publish = dict(action="publish", asset_root=str(trial.root / "assets"), branch=["组","产品","系统","模块","功能"], **ident)
            packet = trial.call("app-handoff", **publish)
            self.assertEqual(packet["case"]["steps"][0]["expected_sources"][0]["source"], rule["source"])
            begin = make_begin(prepare_simulation.make_request(trial.root), packet)
            second, = begin["plans"]
            first = dict(second, action="input", value="SIM-A001", target={"resource-id":"input"},
                         read={"resource-id":"input"})
            begin["plans"] = [first, second]
            for wrong in (dict(attribute="content-desc"), dict(expected="SIM")):
                changed = dict(begin, plans=[dict(first, **wrong), second])
                self.assertIn("双评审", invoke("app-explore", changed)["reason"])
            explored, calls = drive(begin)
            self.assertEqual(explored["status"], "passed")
            self.assertEqual(calls.count("appium_get_element_attribute"), 2)
            self.assertEqual(calls.count("appium_set_value"), 1)
            self.assertEqual(calls.count("appium_gesture"), 1)
            updated = trial.call("test-case-authoring", **dict(computer, annotations={"1":{"expected":"新版预期"}}))
            self.assertNotEqual(updated["candidate_path"], str(pc_file))
            revised_selection = dict(selection, computer_candidate=updated["candidate_path"])
            self.assertEqual(trial.call("app-handoff", action="compare", **revised_selection)["rows"][0]["computer"]["expected"], "新版预期")
            retried = trial.call("test-case-authoring", **dict(phone, observations=[dict(obs[0], typed_input=typed),obs[1]]))
            self.assertEqual(retried["candidate_paths"], [newer])
            self.assertEqual(trial.call("app-handoff", **publish), packet)
            self.assertEqual(original_hashes, hashes())
            revised_rule = dict(rules["finger"][0], source="Q3 辅助说明核对", signal=dict(attribute="content-desc", data_ref="试点数据"))
            changed_rules = dict(rules, finger=[revised_rule, detail])
            draft = trial.call("app-handoff", step_rules=changed_rules, **review)
            self.assertEqual((draft["id"], draft["version"], draft["state"]), (ident["id"], 2, "draft"))
            publish_next = dict(publish, version=2)
            self.assertEqual(call("app-handoff", **publish_next)["status"], "invalid")
            confirm = dict(id=ident["id"], version=2, reviewer="模拟确认人", evidence_kind="simulated")
            trial.call("test-case-authoring", action="confirm_rules", **confirm)
            self.assertEqual(call("app-handoff", **publish_next)["status"], "invalid")
            trial.call("test-case-authoring", action="confirm_full", **confirm)
            next_packet = trial.call("app-handoff", **publish_next)
            self.assertEqual(next_packet["case"]["steps"][0]["signal"]["source"], revised_rule["source"])
            self.assertIn("双评审", invoke("app-explore", dict(begin, version=2))["reason"])
            frame = Path(newer).parent / report["rows"][0]["finger"]["input_evidence"][1]["file"]
            frame.unlink()
            self.assertEqual(call("app-handoff", step_rules=rules, **review)["status"], "invalid")
