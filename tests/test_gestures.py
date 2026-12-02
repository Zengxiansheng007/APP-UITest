import json
from pathlib import Path
import tempfile
import unittest

from examples.handset_media import generate
from p0.public import invoke
from p0.record_entry import decoder


class GestureTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory(dir=".")
        cls.addClassCleanup(temp.cleanup)
        root = Path(temp.name).resolve()
        (root / "pilot.json").write_text(json.dumps(dict(serial="SIM-01", evidence_kind="simulated")))
        video = generate(root / "media", decoder({}))
        options = dict(video=str(video), getevent=str(video.parent / "getevent.txt"), start_device_ms=10000,
                       duration_ms=4600, orientation=0, display_size=[160, 240], x_range=[0,1590], y_range=[0,2390])
        pair = invoke("app-record", dict(root=str(root), mode="finger", evidence_kind="simulated",
                                         simulation=options))["result"]
        cls.request = dict(action="gestures", video=pair["video"], touch=pair["touch"])

    def test_classifies_mixed_recording_and_retains_each_contact(self):
        call = invoke("app-record", self.request)
        self.assertEqual("returned", call["status"], call)
        result = call["result"]
        self.assertTrue(result["verified"])
        actions = result["gestures"]
        self.assertEqual(["tap"]*5 + ["swipe", "tap", "long_press", "multi_touch"], [a["kind"] for a in actions])
        self.assertEqual(["search", "left", "right", "left", "right"], [a["control"] for a in actions[:5]])
        self.assertEqual(["T0005", "T0006"], [a["event_ids"][0] for a in actions[3:5]])
        swipe, tap, hold, multi = actions[5:]
        self.assertEqual(("up", [2190,2401]), (swipe["direction"], swipe["video_interval_ms"]))
        self.assertEqual([210,190,173], [p["y"] for p in swipe["contacts"][0]["points"]])
        self.assertEqual(("order", "T0008"), (tap["control"], tap["event_ids"][0]))
        self.assertEqual(("SIM-A001", [3060,3741], None), (hold["target"], hold["video_interval_ms"], hold["observation"]))
        self.assertEqual(("needs_review", ["T0010","T0011"], [3980,4101]),
                         (multi["status"], multi["event_ids"], multi["video_interval_ms"]))
        self.assertEqual([0,1], [c["slot"] for c in multi["contacts"]])

    def test_only_annotated_frames_supply_targets_and_observed_reactions(self):
        anchors = [dict(event_id="T0001", frame=5), dict(event_id="T0012", frame=109)]
        evidence = dict(event_id="T0009", frame=77, observed_xy=[90,135],
                        bounds=[4,104,156,164], control="Visible row",
                        reaction=dict(frame=93, text="DETAIL-SIM-A001 is visible"))
        call = invoke("app-record", dict(self.request, anchors=anchors, observations=[evidence]))
        self.assertEqual("returned", call["status"], call)
        search, *_, hold, multi = call["result"]["gestures"]
        self.assertEqual((None, "needs_review"), (search["target"], search["status"]))
        self.assertEqual("Visible row", hold["target"])
        self.assertEqual(dict(frame=93, video_ms=3720, text="DETAIL-SIM-A001 is visible"), hold["observation"])
        evidence["reaction"]["frame"] = 109
        call = invoke("app-record", dict(self.request, anchors=anchors, observations=[evidence]))
        self.assertEqual("invalid", call["status"], call)

    def test_inaccurate_alignment_withholds_gestures(self):
        wrong = dict(event_id="T0002", frame=33, observed_xy=[55,38], bounds=[4,20,156,56], control="search")
        call = invoke("app-record", dict(self.request, observations=[wrong]))
        self.assertFalse(call["result"]["verified"])
        self.assertEqual([], call["result"]["gestures"])

    def test_first_use_of_slot_with_only_y_keeps_earlier_gestures(self):
        path = Path(self.request["touch"])
        with tempfile.TemporaryDirectory(dir=".") as temp:
            sample = Path(temp) / path.name
            pair = json.loads(path.read_text("utf-8"))
            # Reduced final contact of recording 25594607, translated into the fixture clock.
            pair["raw_getevent"] += """
[ 14.450000] EV_ABS ABS_MT_SLOT 00000009
[ 14.450000] EV_ABS ABS_MT_TRACKING_ID 000010a2
[ 14.450000] EV_ABS ABS_MT_POSITION_Y 000008c8
[ 14.450000] EV_SYN SYN_REPORT 00000000
[ 14.455000] EV_ABS ABS_MT_TRACKING_ID ffffffff
[ 14.455000] EV_SYN SYN_REPORT 00000000
"""
            sample.write_text(json.dumps(pair))
            seen = dict(event_id="T0002", frame=14, observed_xy=[55,38],
                        bounds=[4,20,156,56], control="search")
            call = invoke("app-record", dict(self.request, touch=str(sample), observations=[seen]))
            self.assertEqual("returned", call["status"], call)
            actions = call["result"]["gestures"]
            self.assertEqual("identified", actions[1]["status"])
            self.assertEqual(("unknown", "needs_review"), (actions[-1]["kind"], actions[-1]["status"]))
            contact = actions[-1]["contacts"][0]
            self.assertEqual([], contact["points"])
            self.assertEqual(dict(device_ms=14450, raw_x=None, raw_y=2248), contact["partial_points"][0])
            partial = dict(seen, event_id="T0013", frame=111)
            observed = invoke("app-record", dict(self.request, touch=str(sample), observations=[seen,partial]))
            self.assertFalse(observed["result"]["verified"])
            failed = observed["result"]["checks"][-1]
            self.assertEqual(("T0013", False), (failed["event_id"], failed["passed"]))
            self.assertIn("坐标不完整", failed["reason"])

    def test_released_slot_retains_its_own_axes_when_new_finger_repeats_position(self):
        path = Path(self.request["touch"])
        with tempfile.TemporaryDirectory(dir=".") as temp:
            sample = Path(temp) / path.name
            pair = json.loads(path.read_text("utf-8"))
            # Slot 1's last complete position was (1300,1900), released before slot 0.
            pair["raw_getevent"] += """
[ 14.450000] EV_ABS ABS_MT_SLOT 00000001
[ 14.450000] EV_ABS ABS_MT_TRACKING_ID 000010a3
[ 14.450000] EV_SYN SYN_REPORT 00000000
[ 14.455000] EV_ABS ABS_MT_TRACKING_ID ffffffff
[ 14.455000] EV_SYN SYN_REPORT 00000000
"""
            sample.write_text(json.dumps(pair))
            seen = dict(event_id="T0002", frame=14, observed_xy=[55,38],
                        bounds=[4,20,156,56], control="search")
            call = invoke("app-record", dict(self.request, touch=str(sample), observations=[seen]))
            self.assertEqual("returned", call["status"], call)
            multi, calibration_tap, repeated = call["result"]["gestures"][-3:]
            self.assertEqual(["T0010","T0011"], multi["event_ids"])
            self.assertEqual([14101,14081], [c["end_ms"] for c in multi["contacts"]])
            point = repeated["contacts"][0]["points"][0]
            self.assertEqual(("tap", 1300, 1900), (repeated["kind"], point["raw_x"], point["raw_y"]))

    def test_later_known_position_cannot_substitute_for_an_unknown_marker_onset(self):
        path = Path(self.request["touch"])
        with tempfile.TemporaryDirectory(dir=".") as temp:
            sample = Path(temp) / path.name
            pair = json.loads(path.read_text("utf-8"))
            pair["raw_getevent"] = "\n".join(line for line in pair["raw_getevent"].splitlines()
                                            if not ("10.200000" in line and "POSITION_X" in line))
            sample.write_text(json.dumps(pair))
            result = invoke("app-record", dict(self.request, touch=str(sample)))["result"]
            self.assertFalse(result["verified"])
            contact = result["contacts"][0]
            self.assertEqual(10200, contact["partial_points"][0]["device_ms"])
            self.assertEqual(10250, contact["points"][0]["device_ms"])
