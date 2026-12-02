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

    def test_join_replays_native_per_frame_clock_with_only_final_pair(self):
        import hashlib
        import json
        from clock_media import metadata_video
        from p0.public import invoke
        with TemporaryDirectory() as temp:
            root = Path(temp)
            bare = root / "bare.mp4"
            subprocess.run([decoder({}), "-v", "error", "-f", "lavfi", "-i",
                            "color=size=32x64:rate=25:duration=1", str(bare)],check=True)
            out = root / "recording.mp4"
            cap = AndroidCapture({"device_path": "/dev/input/event0"},out,"MOCK")
            sources = []
            for i,(origin,first_us) in enumerate([(9500,30000000),(11900,32000000)]):
                path = root / f"source{i}.mp4"
                metadata_video(bare,path,[first_us + n*40000 for n in range(25)])
                sources.append(path)
                cap.parts.append(dict(remote=str(path),origin=origin,ready_device_ms=origin))
            raw = ""
            for i,t in enumerate([10.2,10.55,12.4]):
                for dt,code,value in [(0,"ABS_MT_TRACKING_ID",str(i+1)),(0,"ABS_MT_POSITION_X","0010"),
                                     (0,"ABS_MT_POSITION_Y","0020"),(0,"SYN_REPORT","0"),
                                     (.02,"ABS_MT_TRACKING_ID","ffffffff"),(.02,"SYN_REPORT","0")]:
                    raw += f"[ {t+dt:.6f}] EV_ABS {code} {value}\n"
            pair = dict(schema="android-p0/touch-v1",state="complete",recording_id=out.stem,
                        raw_getevent=raw,evidence_kind="live",x_range=[0,31],y_range=[0,63],orientation=0,
                        active_rect=[0,0,32,64],display_size=[32,64],valid_device_ms=[10010,12900],
                        clock_bridge={"before":"29.90 0.00\nmLastWakeTime=9900 (now)\n29.90 0.00",
                                      "after":"33.00 0.00\nmLastWakeTime=13000 (now)\n33.00 0.00"})
            with patch("p0.record_live.adb",side_effect=lambda *a,**kw: shutil.copyfile(a[-2],a[-1])):
                cap.collect_parts(pair)
            portable = root/"only-two-files"
            portable.mkdir()
            video = portable/out.name
            shutil.copyfile(out,video)
            pair["video"] = dict(file=video.name,sha256=hashlib.sha256(video.read_bytes()).hexdigest(),
                                 **video_info(video,{}))
            touch = video.with_suffix(".touch.json")
            touch.write_text(json.dumps(pair))
            req = dict(action="align", video=str(video),touch=str(touch),observations=[
                dict(event_id="T0002",frame=14,control="mock",bounds=[0,0,32,64],observed_xy=[16,32])])
            reply = invoke("app-record",req)
            self.assertEqual("returned",reply["status"],reply)
            self.assertTrue(reply["result"]["verified"])
            self.assertEqual((50,2960),(pair["video"]["frame_count"],pair["video"]["last_pts_ms"]))
            pair["raw_getevent"] = raw.replace("10.550000","11.550000").replace("10.570000","11.570000")
            touch.write_text(json.dumps(pair))
            self.assertIn("换段空档",invoke("app-record",req)["reason"])
