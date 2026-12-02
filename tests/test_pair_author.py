import json
from pathlib import Path
import tempfile
import unittest

from examples.handset_media import generate
from p0.public import invoke
from p0.record_entry import decoder


class PairAuthorTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=".")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.pilot = dict(serial="SIM-01", goal="查询订单", role="查询员", start_state="已登录订单列表",
                          data="SIM-A001", success="详情显示 SIM-A001", evidence_kind="simulated")

    def record(self, **media):
        (self.root / "pilot.json").write_text(json.dumps(self.pilot), encoding="utf-8")
        video = generate(self.root / "media", decoder({}), **media)
        sim = dict(video=str(video), getevent=str(video.parent / "getevent.txt"), start_device_ms=10000,
                   duration_ms=4600, orientation=0, display_size=[160, 240], x_range=[0,1590], y_range=[0,2390])
        result = invoke("app-record", dict(root=str(self.root), mode="finger", evidence_kind="simulated",
                                           simulation=sim))["result"]
        return dict(action="transcribe", branch="android-appium", mode="finger",
                    video=result["video"], touch=result["touch"])

    def transcribe(self, request):
        call = invoke("test-case-authoring", request)
        self.assertEqual("returned", call["status"], call)
        return call["result"]

    def test_two_originals_generate_one_traceable_case(self):
        request = self.record(core=True)
        result = self.transcribe(request)
        case = json.loads(Path(result["candidate_paths"][0]).read_text("utf-8"))
        self.assertEqual(result["candidates"], [case])
        self.assertEqual([], case["questions"])
        step, = case["steps"]
        self.assertEqual(("点按 SIM-A001", ["T0002"], [2700,2761]), (step["action"], step["event_ids"], step["video_interval_ms"]))
        self.assertEqual(self.pilot["success"], step["expected"])
        self.assertTrue(step["expected_sources"][0]["source"].endswith("#pilot.success"))
        self.assertIn("T0002", step["source"])
        self.assertEqual("已登录订单列表", case["case"]["preconditions"])

    def test_separate_goals_trace_only_their_own_steps_and_previous_output(self):
        self.pilot["goals"] = [
            dict(goal="查找订单", through_control="search", success="出现 SIM-A001 订单行", output="匹配订单行"),
            dict(goal="读取订单详情", through_control="order", success="详情显示 SIM-A001",
                 previous_output="匹配订单行")]
        request = self.record(two_goals=True)
        first, second = self.transcribe(request)["candidates"]
        self.assertEqual([["T0002"]], [s["event_ids"] for s in first["steps"]])
        self.assertEqual([["T0003"]], [s["event_ids"] for s in second["steps"]])
        self.assertEqual([550,601], first["steps"][0]["video_interval_ms"])
        self.assertEqual([2700,2761], second["steps"][0]["video_interval_ms"])
        self.assertEqual("出现 SIM-A001 订单行", first["steps"][0]["expected"])
        self.assertIn("candidate-01.json#output", second["case"]["preconditions"])
        self.assertEqual("匹配订单行", first["output"])

    def test_unsupported_code_and_absent_screen_observations(self):
        self.assertIn("Inspector", invoke("test-case-authoring", dict(action="transcribe", branch="android-appium",
                          mode="inspector", code="driver.click()"))["reason"])
        request = self.record(core=True)
        touch = Path(request["touch"])
        original = json.loads(touch.read_text("utf-8"))
        original["evidence_kind"] = "unclassified-fixture"
        request["inspection_indices"] = [5,68,109]
        touch.write_text(json.dumps(original), encoding="utf-8")
        result = self.transcribe(request)
        self.assertEqual([], result["candidate_paths"])
        self.assertIn("补录", str(result["questions"]))
        frames = result["inspection_frames"]
        self.assertEqual("unmapped", result["review_task"]["clock_method"])
        self.assertFalse(result["review_task"]["verified"])
        self.assertEqual([5,68,109], [f["frame"] for f in frames])
        self.assertTrue(all(not f["event_ids"] and Path(f["file"]).read_bytes().startswith(b"\x89PNG") for f in frames))
        request.update(anchors=[dict(event_id="T0001", frame=5), dict(event_id="T0003", frame=109)],
                       observations=[dict(event_id="T0002", frame=68, bounds=[4,104,156,164],
                                          observed_xy=[80,133], control="订单行", label="SIM-A001",
                                          reaction=dict(frame=69, text="屏幕出现 DETAIL-SIM-A001"))])
        step = self.transcribe(request)["candidates"][0]["steps"][0]
        self.assertEqual("屏幕出现 DETAIL-SIM-A001", step["observation"]["text"])
        self.assertEqual(2760, step["observation"]["video_ms"])
        self.assertEqual(self.pilot["success"], step["expected"])

    def test_inferred_boundary_preserves_missing_expectation_for_one_goal(self):
        request = self.record(two_goals=True)
        request["segments"] = [dict(goal="查找条目", through_event="T0002", output="订单条目", success="无依据预期"),
                               dict(goal=self.pilot["goal"], through_event="T0003", previous_output="订单条目")]
        first, second = self.transcribe(request)["candidates"]
        self.assertEqual("", first["steps"][0]["expected"])
        self.assertIn("成功条件", str(first["questions"]))
        self.assertEqual("详情显示 SIM-A001", second["steps"][0]["expected"])
