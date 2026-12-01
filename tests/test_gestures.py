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
