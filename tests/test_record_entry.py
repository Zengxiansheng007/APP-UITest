import json
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from p0.public import invoke


class RecordEntryTest(unittest.TestCase):
    def test_permission_refusal_never_prompts_operator_to_begin(self):
        with TemporaryDirectory() as root:
            Path(root, "pilot.json").write_text(json.dumps(dict(serial="SIM-01", evidence_kind="simulated")))
            call = invoke("app-record", dict(root=root, mode="finger", evidence_kind="simulated",
                                             simulation=dict(fault="permission")))
            self.assertEqual("returned", call["status"], call)
            result = call["result"]
            self.assertEqual("partial", result["state"])
            self.assertFalse(result["ready"])
            touch = json.loads(Path(result["touch"]).read_text("utf-8"))
            self.assertIsNone(touch["valid_device_ms"])
            self.assertIn("权限", touch["reason"])

    def test_records_decoded_pair_and_conservative_fault_intervals(self):
        from p0.record_entry import decoder
        with TemporaryDirectory(dir=".") as root:
            base = Path(root)
            (base / "pilot.json").write_text(json.dumps(dict(serial="SIM-01", evidence_kind="simulated")))
            video = base / "source.mp4"
            subprocess.run([decoder({}), "-loglevel", "error", "-f", "lavfi", "-i",
                            "color=black:size=32x64:duration=1:rate=25", str(video)], check=True)
            raw = base / "events.txt"
            raw.write_text("[ 10.100000] EV_ABS ABS_MT_TRACKING_ID 00000001\n"
                           "[ 10.100000] EV_SYN SYN_REPORT 00000000\n"
                           "[ 10.200000] EV_ABS ABS_MT_TRACKING_ID ffffffff\n"
                           "[ 10.200000] EV_SYN SYN_REPORT 00000000\n")
            options = dict(video=str(video), getevent=str(raw), start_device_ms=10000, duration_ms=1000,
                           orientation=0, display_size=[32,64], x_range=[0,31], y_range=[0,63])
            for fault in (None, "rotation", "limit", "interruption"):
                with self.subTest(fault=fault):
                    call = invoke("app-record", dict(root=root, mode="finger", evidence_kind="simulated",
                                                     simulation=dict(options, fault=fault)))
                    result = call["result"]
                    self.assertEqual("partial" if fault else "complete", result["state"], result)
                    pair = json.loads(Path(result["touch"]).read_text("utf-8"))
                    self.assertEqual(25, pair["video"]["frame_count"])
                    self.assertEqual(result["recording_id"], Path(result["video"]).stem)
                    self.assertEqual([10000,10960], pair["valid_device_ms"])
                    self.assertEqual(raw.read_text(), pair["raw_getevent"])
                    if fault == "limit":
                        self.assertIn("上限", result["notices"][-1])
            resumed_raw = base / "next-segment.txt"
            resumed_raw.write_text(raw.read_text().replace("[ 10.", "[ 12."))
            resumed = invoke("app-record", dict(root=root, mode="finger", evidence_kind="simulated",
                             previous_touch=result["touch"], simulation=dict(options, start_device_ms=12000,
                             getevent=str(resumed_raw))))["result"]
            continued = json.loads(Path(resumed["touch"]).read_text("utf-8"))
            self.assertEqual("complete", continued["state"])
            self.assertEqual(result["recording_id"], continued["previous_segment"]["recording_id"])
            self.assertEqual(1040, continued["previous_segment"]["gap_ms"])
            with raw.open("a") as stream:
                stream.write("[ 10.980000] EV_ABS ABS_MT_TRACKING_ID 00000002\n"
                             "[ 10.990000] EV_ABS ABS_MT_TRACKING_ID ffffffff\n"
                             "[ 10.990000] EV_SYN SYN_REPORT 00000000\n")
            call = invoke("app-record", dict(root=root, mode="finger", evidence_kind="simulated", simulation=options))
            self.assertIn("可播放画面", call["result"]["reason"])

