import json
import tempfile
import unittest
from pathlib import Path

from examples.explore_simulation import make_trial
from p0.case_projection import project
from p0.exploration import save_json
from p0.publication import ASSETS, digest, read_active
from p0.review_format import human_view, translate


class ProjectionTests(unittest.TestCase):
    def test_review_table_branch_data_and_assertion_share_one_version(self):
        fixture = Path(__file__).resolve().parents[1] / "examples/handwritten-simulated.json"
        case = translate(json.loads(fixture.read_text(encoding="utf-8")), False)
        source, data, human = project(case, "case-1", 2, "qwen")
        self.assertEqual(human, human_view(case))
        self.assertEqual(human.splitlines()[0], "| 序号 | 操作 | 参数/数据 | 预期结果 |")
        self.assertEqual(source["steps"][1]["postconditions"][0]["expected_ref"], "parameter:P1")
        self.assertEqual(data["parameters"], {"公开编号": "QW2026"})
        case["data"]["公开编号"] = "QW2027"
        new_source, new_data, new_human = project(case, "case-1", 2, "qwen")
        self.assertEqual(source, new_source)
        self.assertEqual(new_data["parameters"]["公开编号"], "QW2027")
        self.assertIn("QW2027", new_human)

    def test_no_business_inputs_and_escaped_pointer(self):
        case = dict(title="查询", role="审核员", preconditions="已登录", source="手写", data={},
                    steps=[dict(action="打开", expected="列表可见", source="第一步", data_refs=[])])
        source, data, human = project(case, "case", 1, "list")
        self.assertEqual(data["parameters"], {"预期结果": "列表可见"})
        self.assertEqual(source["steps"][0]["parameter_ids"], [])
        self.assertEqual(human, human_view(case))
        case["data"] = {"编号~/A": "QW"}
        case["steps"][0].update(expected="QW", data_refs=["编号~/A"])
        source, _, _ = project(case, "case", 1, "list")
        self.assertEqual(source["parameter_bindings"][0]["ref"], "test-data:/parameters/编号~0~1A")

    def test_reader_uses_only_public_assets_and_detects_inconsistent_rehashed_files(self):
        for fault in ("valid", "identity", "state", "digest", "branch", "data", "table"):
            with self.subTest(fault=fault), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                make_trial(root)
                (root / "reviews.sqlite3").unlink()
                handoff_path = root / "handoff.json"
                packet = json.loads(handoff_path.read_text(encoding="utf-8"))
                branch = Path(packet["publication"]["branch"])
                manifest_path = branch / "release.json"
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
                if fault == "valid":
                    read_active(root)
                    self.assertFalse((root / "reviews.sqlite3").exists())
                    continue
                if fault == "identity":
                    manifest["version"] += 1
                if fault == "state":
                    manifest["state"] = "superseded"
                if fault == "branch":
                    manifest["branch_id"] = "other"
                if fault in ("digest", "data"):
                    path = branch / ASSETS[1]
                    data = json.loads(path.read_text(encoding="utf-8"))
                    data["parameters"]["编号"] = "SIM-OTHER"
                    save_json(path, data)
                    if fault == "data":
                        manifest["files"][ASSETS[1]] = digest(path)
                if fault == "table":
                    path = branch / ASSETS[2]
                    path.write_text("其他版本", encoding="utf-8")
                    manifest["files"][ASSETS[2]] = digest(path)
                save_json(manifest_path, manifest)
                packet["publication"]["manifest_sha256"] = digest(manifest_path)
                save_json(handoff_path, packet)
                with self.assertRaises(ValueError):
                    read_active(root)
