"""Exercise Android's 180-second native limit on a ten-minute device timeline."""
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from p0.record_entry import decoder, video_info
from p0.record_live import AndroidCapture


class LongRecordingTest(unittest.TestCase):
    def test_single_reader_across_four_native_recorders(self):
        cap = AndroidCapture({"device_path": "/dev/input/event4"}, Path("trial.mp4"), "mock")
        cap.geometry = Mock(return_value=(0, [32, 64]))
        cap.settings_user = "0"
        cap.shell = Mock(side_effect=lambda *cmd: "0" if cmd[0] == "am" else "ready")
        cap.read_touch_setting = Mock(return_value="1")
        time_ms = 0
        cap.clock = lambda: time_ms
        reader = Mock()
        reader.poll.return_value = None
        cap.processes["getevent"] = reader

        def start(name, command, log):
            self.assertEqual(name, "screenrecord")
            self.assertIn("--time-limit 180 ", command)
            started = time_ms
            process = Mock()
            process.poll.side_effect = lambda: 0 if time_ms - started >= 180000 else None
            cap.processes[name] = process

        def tick(_):
            nonlocal time_ms
            time_ms += 1000
            return False

        cap.spawn = start
        cap.start_part(0)
        pair = dict(orientation=0, display_size=[32, 64], video_origin_device_ms=0, valid_device_ms=[0, 0])
        notices = []
        with patch("p0.record_live.time.sleep", side_effect=tick):
            reason = cap.monitor(pair, lambda msg: notices.append(time_ms))
        self.assertIn("上限", reason)
        self.assertEqual(time_ms, 600000)
        self.assertEqual(notices, [590000])
        self.assertEqual([p["origin"] for p in cap.parts], [0, 180000, 360000, 540000])
        self.assertIs(cap.processes["getevent"], reader)

    def test_join_keeps_timestamps_and_checks_gap_contacts(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            for seconds in (180, 60):
                subprocess.run([decoder({}), "-v", "error", "-f", "lavfi", "-i",
                                f"color=size=32x64:rate=1:duration={seconds}",
                                str(root / f"{seconds}.mp4")], check=True)
            for at, in_gap in [(590000, False), (180500, True)]:
                folder = root / str(at)
                folder.mkdir()
                cap = AndroidCapture({"device_path": "/dev/input/event4"}, folder / "test.mp4", "mock")
                cap.parts = [dict(remote=str(root / f"{length}.mp4"), origin=origin, ready_device_ms=origin)
                             for length, origin in [(180, 0), (180, 181000), (180, 362000), (60, 543000)]]
                pair = dict(raw_getevent=f"[ {at/1000:.3f}] EV_ABS ABS_MT_TRACKING_ID 00000001\n"
                                         f"[ {(at+50)/1000:.3f}] EV_ABS ABS_MT_TRACKING_ID ffffffff\n")
                def pull(*args, **kwargs):
                    shutil.copyfile(args[-2], args[-1])
                with patch("p0.record_live.adb", side_effect=pull):
                    if in_gap:
                        with self.assertRaisesRegex(ValueError, "换段空档"):
                            cap.collect_parts(pair)
                    else:
                        cap.collect_parts(pair)
                info = video_info(cap.video, {})
                self.assertEqual((info["frame_count"], info["last_pts_ms"]), (600, 602000))
                self.assertEqual(len(pair["video_parts"]), 4)
