import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from p0.exploration import Exploration
from p0.review import ReviewStore
from test_explore import draft_plan, CapturedDevice


class ExplorationSessionTest(unittest.TestCase):
    def test_formal_trace_is_bound_to_handoff_and_final_version(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            pilot = dict(serial="s", package="test.app", role="tester", data="QW2026",
                         start_state="new chat", version="1", activity="Main", start_text="Chat")
            (root / "pilot.json").write_text(json.dumps(pilot))
            case = dict(title="draft", role="tester", data={"id": "QW2026"}, preconditions="new chat",
                        source="recording", steps=[dict(action="tap", expected="草稿等于 QW2026",
                                                      data_refs=["id"], source="recording")])
            store = ReviewStore(root)
            key = store.create(case)
            store.confirm_rules(key, 1)
            store.finalize(key, 1)
            (root/"handoff.json").write_text(json.dumps(dict(review_id=key, version=1, case=case,
                pilot_sha256=hashlib.sha256((root/"pilot.json").read_bytes()).hexdigest())))
            session = Exploration(root)
            session.select(key, 1, formal=True)
            with patch("p0.exploration.observe", return_value=dict(pilot, texts=["Chat"])):
                session.prepare(True)
            session.device = CapturedDevice(["wrong target", "initial", "other", "inspect", "QW2026"])
            unsent = session.step(dict(draft_plan(), target={"resource-id": "absent"}))
            self.assertEqual("not-sent", unsent["action_state"])
            with self.assertRaisesRegex(ValueError, "已执行"):
                session.resume()
            self.assertEqual([], session.device.taps)
            pending = session.step(dict(draft_plan(), on_timeout="pending"))
            self.assertEqual("pending", pending["status"])
            self.assertIn("inspect", session.page())
            result = session.resume()
            self.assertEqual([(60, 60)], session.device.taps)
            self.assertEqual([unsent, pending], [a["result"] for a in session.report["steps"][0]["attempts"]])
            self.assertEqual("passed", result["status"])
            saved = json.loads(session.report_path.read_text(encoding="utf-8"))
            self.assertEqual(case, saved["review"]["case"])
            self.assertEqual("passed", saved["status"])
            self.assertTrue(saved["formal"])
            self.assertEqual("QW2026", saved["steps"][0]["result"]["actual"])
            with self.assertRaises(ValueError):
                session.step(draft_plan())
