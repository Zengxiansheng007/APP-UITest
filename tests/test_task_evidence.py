import hashlib
import json
from pathlib import Path
import struct
import tempfile
import unittest
import zlib

from p0 import evidence_entry
from p0.public import invoke


def pixel(rgb):
    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))
    return (bytes.fromhex("89504e470d0a1a0a") + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(bytes([0, *rgb]))) + chunk(b"IEND", b""))


class TaskEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.folder = self.root / "tasks" / "switch"
        self.folder.mkdir(parents=True)
        self.case = dict(case_id="city", version="v2", steps=[])
        self.manifest = dict(task_id="switch", environment={"package": "test.city"}, cases=[self.case])
        self.query = dict(root=str(self.root), task_id="switch")

    def file(self, name, raw):
        (self.folder / name).write_bytes(raw)
        return dict(path=name, sha256=hashlib.sha256(raw).hexdigest())

    def img(self, name, rgb, **annotations):
        return dict(self.file(name, pixel(rgb)), **dict({"role": "assertion", "moment": "result"}, **annotations))

    def step(self, number, attempts, **fields):
        self.case["steps"].append(dict(step=str(number), attempts=attempts, **fields))

    def index(self, **selection):
        manifest = self.folder / "task.json"
        manifest.write_text(json.dumps(self.manifest, ensure_ascii=False), encoding="utf-8")
        return evidence_entry.run(dict(self.query, **selection))["cases"][0]["steps"]

    def observation(self, attempt, city, **fields):
        tree = f'<hierarchy><node package="test.city" resource-id="label" text="{city}"/></hierarchy>'
        return dict(attempt_id=attempt, actual=city, action_state="observed", **fields,
                    read=dict(selector={"resource-id": "label"}, attribute="text", expected="泸州市"),
                    artifacts={"evidence": self.file(f"{attempt}.xml", tree.encode())})

    def test_c04_occurrences_survive_filtering_and_share_only_identical_bytes(self):
        self.step(1, [dict(images=[self.img("first.png", [0, 0, 1])])])
        self.step(2, [dict(images=[self.img("same.png", [0, 0, 1]),
                                   self.img("selected.png", [0, 0, 2], role="context"),
                                   self.img("other.png", [1, 1, 1], relevance="irrelevant", reason="系统音量面板"),
                                   self.img("uncertain.png", [0, 0, 3], relevance="uncertain", reason="遮住站点名称")])])
        first, second = self.index()
        representative = first["attempts"][0]["images"][0]
        rows = second["attempts"][0]["images"]
        self.assertEqual([row["decision"] for row in rows], ["duplicate", "keep", "exclude", "review"])
        self.assertEqual(rows[0]["display_path"], representative["original"])
        self.assertNotEqual(rows[0]["original"], representative["original"])
        self.assertEqual(rows[1]["role"], "context")
        self.assertIsNone(rows[2]["display_path"])
        self.assertEqual(rows[2]["reason"], "系统音量面板")
        self.assertTrue(all(Path(row["original"]).is_file() for row in rows))
        self.assertEqual(self.index(case_id="city", step=2), [second])
        with self.assertRaises(ValueError):
            self.index(step=2)

    def test_c05_c06_separate_retries_original_gaps_and_control_vs_transition(self):
        image = self.img("first.png", [1, 2, 3])
        one = self.observation("one", "成都市", images=[image])
        two = self.observation("two", "泸州市", images=[], evidence_gaps=["截图缺失：补采失败，结果页已离开"])
        three = self.observation("three", "泸州市", images=[dict(image, moment="supplement", source_gap="two")])
        self.step(1, [one, two, three], expected="泸州市")
        self.step(2, [self.observation("four", "泸州市", images=[image])], expected="无旧城市闪现",
                  assertion_kind="transition")
        self.step(3, [self.observation("five", "泸州市", images=[image])])
        self.step(4, [])
        a, b, c, d = self.index()
        first, second, supplement = a["attempts"]
        self.assertEqual([first["business_status"], second["business_status"]], ["failed", "passed"])
        self.assertEqual([first["actual"], second["actual"]], ["成都市", "泸州市"])
        self.assertTrue(set(two["evidence_gaps"]).issubset(second["evidence_gaps"]))
        self.assertTrue(any("录像缺项" in gap for gap in second["evidence_gaps"]))
        self.assertEqual(supplement["images"][0]["source_gap"], "two")
        self.assertEqual(b["attempts"][0]["business_status"], "pending")
        self.assertIn("转场", b["attempts"][0]["business_reason"])
        self.assertEqual(c["attempts"][0]["business_status"], "observed")
        self.assertFalse(d["attempts"])

    def test_public_classification_binds_occurrence_and_survives_rebuild(self):
        image = self.img("orig.png", [1, 2, 3])
        for n in (1, 2):
            self.step(n, [dict(attempt_id="first", images=[image])])
        self.index()
        original_manifest = (self.folder / "task.json").read_bytes()
        original_frame = (self.folder / "orig.png").read_bytes()
        request = dict(self.query, action="classify_image", case_id="city", step=1, attempt_id="first",
                       image_index=1, sha256=image["sha256"], role="context", relevance="irrelevant", reason="输入法弹层")
        self.assertEqual(invoke("app-evidence", dict(request, sha256="0"*64))["status"], "invalid")
        self.assertEqual(invoke("app-evidence", request)["status"], "returned")
        first, second = evidence_entry.run(self.query)["cases"][0]["steps"]
        a, b = [step["attempts"][0]["images"][0] for step in (first, second)]
        self.assertEqual((a["decision"], a["role"], a["reason"]), ("exclude", "context", "输入法弹层"))
        self.assertEqual((b["decision"], b["role"]), ("keep", "assertion"))
        change = invoke("app-evidence", dict(request, relevance="uncertain", reason="待确认所属步骤"))
        self.assertEqual(change["result"]["cases"][0]["steps"][0]["attempts"][0]["images"][0]["decision"], "review")
        self.assertEqual((self.folder / "task.json").read_bytes(), original_manifest)
        self.assertEqual((self.folder / "orig.png").read_bytes(), original_frame)

    def test_registered_expected_and_action_receipt_control_the_verdict(self):
        obs = self.observation("a", "泸州市")
        obs["read"]["expected"] = "泸州市"
        self.step(1, [obs], assertion_kind="control", expected="应该显示选定城市")
        def status():
            return self.index()[0]["attempts"][0]["business_status"]
        self.assertEqual(status(), "pending")
        self.case["steps"][0]["expected_value"] = "泸州市"
        self.assertEqual(status(), "passed")
        obs["read"]["expected"] = "自贡市"
        self.assertEqual(status(), "pending")
        obs["read"]["expected"] = "泸州市"
        for state, raw in (("sent", {"isError": True}), ("sent", {}), ("unknown", {"structuredContent":"ok"})):
            obs["action_state"] = state
            obs["artifacts"]["receipt"] = self.file("action.json", json.dumps(raw).encode())
            self.assertEqual(status(), "pending")
        obs["action_state"] = "sent"
        self.assertEqual(status(), "passed")

    def test_recording_hash_device_session_timezone_and_real_interval(self):
        identity = dict(task_id="switch", device="SIM-01", sessionId="session-1")
        at = "2026-12-10T10:00:01+08:00"
        segment = dict(identity=dict(identity, attempt_id="segment-1"), status="saved",
                       started_at="2026-12-10T10:00:00+08:00", stopped_at="2026-12-10T10:00:02+08:00",
                       start_receipt=self.file("start.json", b"{}"), stop_receipt=self.file("stop.json", b"{}"),
                       video=dict(self.file("clip.mp4", b"fixture"), coverage_start_s=0, coverage_end_s=2),
                       reason="")
        self.manifest["recordings"] = {"segment-1": segment}
        obs = dict(identity=identity, observed_at=at, attempt_id="base")
        self.step(1, [obs])
        def video():
            return self.index()[0]["attempts"][0]["artifacts"].get("video")
        self.assertEqual(video()["offset_s"], 1)
        self.assertIn("主机时钟估算", video()["offset_basis"])
        segment["stopped_at"] = "2026-12-10T10:05:00+08:00"
        self.assertIsNone(video())
        self.assertIn("未知", evidence_entry.run(self.query)["recordings"]["segment-1"]["wall_clock_coverage"])
        segment["stopped_at"] = "2026-12-10T10:00:02+08:00"
        segment["status"] = "partial"
        self.assertIsNone(video())
        segment["status"] = "saved"
        for update in (dict(device="other"), dict(sessionId="other"), dict(task_id="other")):
            obs["identity"] = dict(identity, **update)
            self.assertIsNone(video())
        obs["identity"] = identity
        for time in (None, at[:-6], "2026-12-10T10:00:03+08:00"):
            obs["observed_at"] = time
            self.assertIsNone(video())
        obs["observed_at"] = at
        (self.folder / "clip.mp4").write_bytes(b"changed")
        self.assertIsNone(video())
        index = evidence_entry.run(self.query)
        self.assertEqual(index["recordings"]["segment-1"]["status"], "gap")

    def test_invalid_artifacts_cannot_prove_reading(self):
        attempt = self.observation("one", "泸州市")
        self.step(1, [attempt], expected="泸州市")
        attempt["read"]["selector"] = {"text": "泸州市"}
        self.assertEqual(self.index()[0]["attempts"][0]["business_status"], "pending")
        attempt["read"]["selector"] = {"resource-id": "label"}
        (self.folder / "one.xml").write_bytes(b"changed")
        result = self.index()[0]["attempts"][0]
        self.assertFalse(result["artifacts"]["evidence"]["path"])
        self.assertTrue(any("摘要" in reason for reason in result["evidence_gaps"]))
        self.assertEqual(result["business_status"], "pending")
        attempt["artifacts"]["evidence"]["path"] = "../other/test.xml"
        self.assertIn("不属于本任务", self.index()[0]["attempts"][0]["evidence_gaps"][0])


if __name__ == "__main__":
    unittest.main()
