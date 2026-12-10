from datetime import datetime
from pathlib import Path
import os
import shutil
import tempfile
import unittest
from unittest.mock import patch

from p0.task_capture import capture_observation, recapture_observation, recording_segment
from p0.exploration import load_json
from examples import explore_simulation
from p0.public import invoke


def receipt(value):
    return {"structuredContent": value}


class TaskCaptureTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name) / "task"
        self.folder.mkdir()
        self.identity = dict(task_id="task", case_id="P0-01", version="v2", attempt_id="a1",
                             step_id="s1", device="sim", sessionId="simulation")
        self.tree = receipt('<hierarchy><node resource-id="site" text="泸州市"/></hierarchy>')
        self.frame = receipt({"path": str(Path("examples/computer-detail.png").resolve())})
        self.event = dict(tree=self.tree, screenshot={"isError": True},
                          read=dict(selector={"resource-id": "site"}, elementUUID="site", attribute="text"),
                          read_receipt=receipt("泸州市"), action_state="sent", action_receipt=receipt("ok"))
        self.retry = dict(tree=self.tree, confirm_tree=self.tree, screenshot=self.frame,
                          device="sim", sessionId="simulation")

    def test_missing_image_preserves_receipt_and_recapture_is_idempotent(self):
        original = capture_observation(self.folder, self.identity, self.event)
        self.assertEqual(capture_observation(self.folder, self.identity, self.event), original)
        self.assertEqual(original["actual"], "泸州市")
        self.assertEqual(load_json(self.folder / original["artifacts"]["receipt"]["path"]), receipt("ok"))
        self.assertTrue(any("截图缺失" in gap for gap in original["evidence_gaps"]))
        saved = recapture_observation(self.folder, original, self.retry)
        image, = saved["images"]
        self.assertEqual(image["source_gap"], self.identity)
        self.assertEqual(image["moment"], "supplement")
        self.assertTrue((self.folder / image["path"]).is_file())
        self.assertFalse(original["images"])
        self.assertEqual(saved, recapture_observation(self.folder, original, dict(self.retry, screenshot={})))

    def test_changed_or_unavailable_frame_consumes_only_round(self):
        for n, retry in enumerate([dict(self.retry, tree=receipt("<other/>")),
                                    dict(self.retry, confirm_tree=receipt("<other/>")),
                                    dict(self.retry, screenshot={"isError": True})]):
            original = capture_observation(self.folder, dict(self.identity, attempt_id=n+1), self.event)
            failed = recapture_observation(self.folder, original, retry)
            self.assertFalse(failed["images"])
            self.assertTrue(failed["evidence_gaps"])
            self.assertEqual(failed, recapture_observation(self.folder, original, self.retry))

    def test_uncertain_submission_only_archives_current_tree(self):
        original = capture_observation(self.folder, self.identity, dict(self.event, action_state="uncertain"))
        with self.assertRaisesRegex(ValueError, "只读"):
            recapture_observation(self.folder, original, dict(self.retry, action_receipt=receipt("ok")))
        result = recapture_observation(self.folder, original, self.retry)
        self.assertEqual(result["images"], [])
        self.assertIn("送达未知", result["evidence_gaps"][0])
        self.assertTrue((self.folder / result["artifacts"]["evidence"]["path"]).is_file())
        self.assertEqual(len(list(self.folder.rglob("action_receipt.json"))), 1)

    def start_published(self):
        request = explore_simulation.make_trial(self.folder)
        started = invoke("app-ui-test", dict(entry="app-explore", input=dict(action="start_task",
                         root=str(self.folder), product_dir=str(self.folder / "product"),
                         module="站点", mode="published")))
        request["task_id"] = started["result"]["task_id"]
        return request

    def test_formal_entry_never_repeats_submission_for_missing_screenshot(self):
        request = self.start_published()
        screenshot_count = 0

        def fail_first_result(entry, body):
            nonlocal screenshot_count
            if body.get("tool", "").endswith("appium_screenshot"):
                screenshot_count += 1
                if screenshot_count == 2:
                    body = dict(body, receipt={"isError": True})
            return invoke(entry, body)

        with patch.object(explore_simulation, "invoke", side_effect=fail_first_result):
            result, calls = explore_simulation.drive(request)
        trace = load_json(Path(result["report"]))
        self.assertEqual(trace["status"], "passed")
        self.assertEqual(calls.count("appium_gesture"), 1)
        first = trace["steps"][0]["result"]
        self.assertIn("confirmed_at", first["recapture_rounds"]["screenshot"])
        self.assertTrue((Path(result["report"]).parent / first["screenshot"]).exists())
        value = next(call for call in trace["calls"] if call["phase"] == "value")
        self.assertTrue((Path(result["report"]).parent / value["receipt_file"]).is_file())

    def test_public_formal_receipts_join_only_the_same_segment_and_image_occurrence(self):
        request = self.start_published()
        scope = dict(root=str(self.folder), task_id=request["task_id"])
        video = next(Path("examples/fixtures/order-handset").glob("*.mp4")).resolve()
        def begin_segment(entry, body):
            if body.get("tool", "").endswith("appium_screenshot"):
                body = dict(body, receipt=self.frame)  # Two occurrences of the same controlled candidate.
            reply = invoke(entry, body)
            if body.get("action") == "begin":
                result = invoke("app-explore", dict(scope, action="recording", segment_id="sim", event=dict(
                    action="start", observed_at="2026-12-10T10:00:00+00:00", receipt=receipt("started"))))
                self.assertEqual(result["result"]["status"], "recording")
            return reply
        with patch.object(explore_simulation, "invoke", side_effect=begin_segment), patch("p0.explore_entry.datetime") as clock:
            clock.now.return_value = datetime.fromisoformat("2026-12-10T10:00:01+00:00")
            result, _ = explore_simulation.drive(request)
        self.assertEqual(result["status"], "closing")
        with patch("p0.task_capture.video_info", return_value=dict(first_pts_ms=0, last_pts_ms=2000, times=[0,2000])):
            final = invoke("app-explore", dict(scope, action="recording", segment_id="sim", event=dict(
                action="stop", observed_at="2026-12-10T10:00:02+00:00", receipt=receipt(str(video)))))
        self.assertEqual(final["result"]["status"], "passed")
        index = invoke("app-evidence", scope)["result"]
        case = index["cases"][0]
        rows = [step["attempts"][0] for step in case["steps"]]
        for row in rows:
            self.assertEqual(row["observed_at"], "2026-12-10T10:00:01+00:00")
            self.assertEqual(row["artifacts"]["video"]["offset_s"], 1.0)
            self.assertEqual(row["evidence_kind"], "simulated")
            self.assertEqual(row["device"], row["identity"]["device"])
        self.assertIn("模拟设备", Path(final["result"]["html"]).read_text(encoding="utf8"))
        images = [image for row in rows for image in row["images"]]
        self.assertIn("duplicate", {i["decision"] for i in images})
        frame = rows[0]["images"][0]
        review = invoke("app-evidence", dict(scope, action="classify_image", case_id=case["case_id"],
                        step=case["steps"][0]["step"], attempt_id=rows[0]["attempt_id"], image_index=1,
                        sha256=frame["sha256"], role="context", relevance="irrelevant", reason="仅展示模拟起点"))
        self.assertEqual(review["result"]["cases"][0]["steps"][0]["attempts"][0]["images"][0]["decision"], "exclude")

    def test_formal_entry_captures_unknown_submission_context(self):
        request = self.start_published()
        result, calls = explore_simulation.drive(request, "permission")
        self.assertEqual(calls.count("appium_gesture"), 1)
        context = result["result"]["fault_observation"]
        self.assertEqual(context["moment"], "unknown")
        for key in ("screenshot", "tree"):
            self.assertTrue((Path(result["report"]).parent / context[key]).is_file())

    def test_later_recapture_preserves_original_and_reuses_single_round(self):
        request = explore_simulation.make_trial(self.folder)
        complete, _ = explore_simulation.drive(request)
        report = Path(complete["report"])
        original = report.read_bytes()
        query = dict(root=str(self.folder), review_id=request["review_id"], version=request["version"],
                     attempt=complete["attempt"], step=1, kind="exploration")
        start = dict(query, action="recapture", sessionId=request["sessionId"], context=request["context"])
        state = invoke("app-explore", start)["result"]
        tree = explore_simulation.xml(explore_simulation.DETAIL, "SIM-A001")
        for tool, value in [("appium_mobile_device_info", {"serial": "SIM-01"}),
                            ("appium_get_page_source", tree), ("appium_screenshot", self.frame["structuredContent"]),
                            ("appium_get_page_source", tree)]:
            call = state["next"]
            self.assertTrue(call["tool"].endswith(tool))
            state = invoke("app-explore", dict(query, action="recapture_reply", supplement=state["attempt"],
                           token=call["token"], tool=call["tool"], receipt=receipt(value)))["result"]
        self.assertEqual(state["status"], "captured")
        self.assertEqual(invoke("app-explore", start)["result"], state)
        row, = invoke("app-evidence", query)["result"]["steps"]
        self.assertEqual(row["supplements"], [state])
        self.assertEqual(report.read_bytes(), original)

    def test_interrupted_recording_preserves_verified_coverage(self):
        video = next(Path("examples/fixtures/order-handset").glob("*.mp4")).resolve()
        ident = dict(self.identity, attempt_id="video")
        recording = recording_segment(self.folder, ident, {"action": "start", "receipt": receipt("ok")})
        self.assertEqual(recording["status"], "recording")
        end = dict(action="stop", receipt=receipt(dict(path=str(video))), interruption_reason="录制中断")
        with patch("p0.task_capture.video_info", return_value=dict(first_pts_ms=0, last_pts_ms=1200, times=[0, 1200])):
            segment = recording_segment(self.folder, ident, end)
        self.assertEqual(segment["status"], "partial")
        self.assertEqual(segment["video"]["coverage_end_s"], 1.2)
        frame = dict(segment["video"], offset_s=0.8)
        row = capture_observation(self.folder, self.identity, dict(self.event, video=frame))
        self.assertEqual(row["artifacts"]["video"]["offset_s"], 0.8)
        with self.assertRaisesRegex(ValueError, "覆盖区间"):
            capture_observation(self.folder, dict(self.identity, attempt_id="a2"),
                                dict(self.event, video=dict(frame, offset_s=1.3)))

    @unittest.skipUnless(os.environ.get("P0_FFMPEG") or shutil.which("ffmpeg"), "需要本地 FFmpeg")
    def test_extract_actual_frame_from_archived_original(self):
        original = next(Path("examples/fixtures/order-handset").glob("*.mp4")).resolve()
        ident = dict(self.identity, attempt_id="recording")
        recording_segment(self.folder, ident, {"action": "start", "receipt": receipt("ok")})
        segment = recording_segment(self.folder, ident, {"action": "stop", "receipt": receipt(str(original))})
        self.assertEqual(segment["status"], "saved", segment["reason"])
        self.assertGreater(segment["video"]["coverage_end_s"], 0.52)
        obs = capture_observation(self.folder, self.identity, dict(self.event, extract_frame=True,
                                  video=dict(segment["video"], offset_s=0.52)))
        frame, = obs["images"]
        self.assertEqual(frame["moment"], "keyframe")
        self.assertEqual(frame["video"], segment["video"]["path"])
        self.assertEqual(frame["offset_s"], 0.52)
        self.assertEqual(frame["offset_basis"], "解码帧 PTS")
        self.assertTrue((self.folder / frame["path"]).read_bytes().startswith(b"\x89PNG"))
