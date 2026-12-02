import json
import tempfile
import unittest
from pathlib import Path

from examples.handset_media import generate
from p0.public import invoke
from p0.record_entry import decoder


class AlignmentTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(dir=".")
        cls.addClassCleanup(cls.temp.cleanup)
        root = Path(cls.temp.name).resolve()
        (root / "pilot.json").write_text(json.dumps(dict(serial="SIM-01", evidence_kind="simulated")))
        video = generate(root / "media", decoder({}))
        (video.parent / "fixture-truth.json").unlink()
        options = dict(video=str(video), getevent=str(video.parent / "getevent.txt"), start_device_ms=10000,
                       duration_ms=4600, orientation=0, display_size=[160, 240], x_range=[0,1590], y_range=[0,2390])
        cls.pair = invoke("app-record", dict(root=str(root), mode="finger", evidence_kind="simulated",
                                             simulation=options))["result"]
        cls.request = dict(action="align", video=cls.pair["video"], touch=cls.pair["touch"])

    def test_decodes_same_pair_and_checks_independent_middle_frames(self):
        response = invoke("app-record", self.request)
        self.assertEqual("returned", response["status"], response)
        result = response["result"]
        self.assertTrue(result["verified"], result["checks"])
        self.assertEqual(["T0001", "T0012"], result["calibration_ids"])
        search = next(c for c in result["checks"] if c["event_id"] == "T0002")
        self.assertEqual((550, 560, 10, 14, "search"), tuple(search[k] for k in
                         ("mapped_ms", "observed_ms", "error_ms", "frame", "control")))
        self.assertEqual(12, len(result["contacts"]))

    def test_later_red_dot_of_held_contact_cannot_mask_start_time_error(self):
        path = Path(self.request["touch"])
        with tempfile.TemporaryDirectory(dir=".") as temp:
            modified = Path(temp) / path.name
            pair = json.loads(path.read_text("utf-8"))
            pair["raw_getevent"] = pair["raw_getevent"].replace("13.060000", "13.715000")
            modified.write_text(json.dumps(pair))
            result = invoke("app-record", dict(self.request, touch=str(modified)))["result"]
            self.assertFalse(result["verified"])
            hold = next(c for c in result["checks"] if c["event_id"] == "T0009")
            self.assertEqual((77, 635), (hold["frame"], hold["error_ms"]))

    def test_same_calibration_frame_cannot_serve_as_independent_observation(self):
        anchors = [dict(event_id="T0001",frame=5), dict(event_id="T0012",frame=109)]
        fake = dict(event_id="T0002", frame=5, observed_xy=[55,38], control="search", bounds=[4,20,156,56])
        call = invoke("app-record", dict(self.request, anchors=anchors, observations=[fake]))
        self.assertEqual("invalid", call["status"])

    def test_rotation_scaling_and_wrong_control_are_checked_independently(self):
        path = Path(self.request["touch"])
        with tempfile.TemporaryDirectory(dir=".") as temp:
            modified = Path(temp) / path.name
            pair = json.loads(path.read_text("utf-8"))
            pair.update(orientation=1, display_size=[320,480], active_rect=[32,48,288,432])
            modified.write_text(json.dumps(pair))
            # The video still shows SEARCH at frame 14. Rotating the trace must not move that observation.
            o = dict(event_id="T0002",frame=14, observed_xy=[55,38], bounds=[4,20,156,56],control="search")
            result = invoke("app-record", dict(self.request, touch=str(modified), observations=[o]))["result"]
            self.assertFalse(result["verified"])
            self.assertEqual([36,149], result["checks"][0]["xy"])
            self.assertEqual(10, result["checks"][0]["error_ms"])

    def test_native_pair_requires_same_recording_clock_evidence(self):
        path = Path(self.request["touch"])
        with tempfile.TemporaryDirectory(dir=".") as temp:
            modified = Path(temp) / path.name
            pair = json.loads(path.read_text("utf-8"))
            pair["evidence_kind"] = "live"
            modified.write_text(json.dumps(pair))
            observation = dict(event_id="T0002", frame=14, observed_xy=[55,38],
                               bounds=[4,20,156,56], control="search")
            response = invoke("app-record", dict(self.request, touch=str(modified), observations=[observation]))
            self.assertEqual("invalid", response["status"])
            self.assertIn("时钟", response["reason"])

    def test_device_track_and_bracketing_clocks_bound_independent_middle_point(self):
        import hashlib
        from clock_media import metadata_video
        source = Path(self.request["video"])
        with tempfile.TemporaryDirectory(dir=".") as temp:
            video = Path(temp) / source.name
            touch = video.with_suffix(".touch.json")
            pair = json.loads(Path(self.request["touch"]).read_text("utf-8"))
            count = pair["video"]["frame_count"]
            metadata_video(source, video, [30000000+i*40000 for i in range(count)])
            pair["video"]["sha256"] = hashlib.sha256(video.read_bytes()).hexdigest()
            pair.update(evidence_kind="live", video_origin_device_ms=9500, clock_bridge={
                "before": "29.90 0.00\nmLastWakeTime=9900 (now)\n29.90 0.00",
                "after": "35.00 0.00\nmLastWakeTime=15000 (now)\n35.00 0.00"})
            touch.write_text(json.dumps(pair))
            observation = dict(event_id="T0002", frame=14, observed_xy=[55,38],
                               bounds=[4,20,156,56], control="search")
            req = dict(self.request, touch=str(touch), video=str(video), observations=[observation])
            import subprocess
            from unittest.mock import patch
            with patch("subprocess.run", wraps=subprocess.run) as launched:
                response = invoke("app-record", req)
            extraction, = [call for call in launched.call_args_list if "0:d:0" in call.args[0]]
            self.assertEqual(getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
                             extraction.kwargs.get("creationflags", 0))
            self.assertEqual("returned", response["status"], response)
            result = response["result"]
            self.assertEqual("winscope-elapsed-uptime", result["clock_method"])
            check = result["checks"][0]
            self.assertTrue(check["passed"], check)
            self.assertEqual((555, 560, 12), (check["mapped_ms"],check["observed_ms"],check["worst_error_ms"]))
            ends = [dict(event_id=event, frame=frame, observed_xy=[80,8], bounds=[0,0,160,16],
                         control="业务控件") for event, frame in (("T0001",5), ("T0012",109))]
            def annotated(items):
                return invoke("app-record", dict(req, action="gestures", observations=items))
            annotated_pair = annotated([*ends, observation])
            self.assertEqual("returned", annotated_pair["status"], annotated_pair)
            self.assertTrue(annotated_pair["result"]["verified"])
            self.assertEqual({"T0001","T0002","T0012"}, {c["event_id"] for c in annotated_pair["result"]["checks"]})
            self.assertEqual([], annotated_pair["result"]["calibration_ids"])
            business = annotated_pair["result"]["gestures"]
            for action, event in ((business[0], "T0001"), (business[-1], "T0012")):
                self.assertEqual(([event], "业务控件", "identified"),
                                 (action["event_ids"], action["target"], action["status"]))
            self.assertFalse(annotated(ends)["result"]["verified"])
            self.assertFalse(annotated([dict(ends[0], frame=40), observation])["result"]["verified"])
            anchored = dict(req, observations=ends, anchors=[dict(event_id=o["event_id"], frame=o["frame"],
                            observation="首尾按下无页面变化", no_business_effect=True) for o in ends])
            self.assertEqual("invalid", invoke("app-record", anchored)["status"])
            pair["clock_bridge"]["after"] = "35.00 0.00\nmLastWakeTime=15000 (now)\n35.12 0.00"
            touch.write_text(json.dumps(pair))
            check = invoke("app-record", req)["result"]["checks"][0]
            self.assertLess(check["error_ms"], 100)
            self.assertGreater(check["worst_error_ms"], 100)
            self.assertFalse(check["passed"])
            pair["clock_bridge"]["after"] = [
                pair["clock_bridge"]["after"],
                "35.00 0.00\nmLastWakeTime=15000 (now)\n35.00 0.00",
                "35.00 0.00\nFailed to write while dumping service power: Broken pipe\n35.00 0.00",
                "31.00 0.00\nmLastWakeTime=12000 (now)\n31.00 0.00"]  # During capture; cannot constrain its end.
            touch.write_text(json.dumps(pair))
            check = invoke("app-record", req)["result"]["checks"][0]
            self.assertTrue(check["passed"])
            self.assertEqual(12, check["worst_error_ms"])
