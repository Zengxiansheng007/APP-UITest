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
