import tempfile
import unittest
from pathlib import Path

from p0.public import invoke
from p0.replay import inspect_trace


class AppiumExploreTests(unittest.TestCase):
    def test_session_device_mismatch_or_missing_serial_blocks_before_target(self):
        from examples.explore_simulation import make_trial, drive
        with tempfile.TemporaryDirectory() as temp:
            request = make_trial(Path(temp))
            for fault in ("other-device", "unknown-device"):
                with self.subTest(fault=fault):
                    state, calls = drive(request, fault)
                    self.assertEqual((state["status"], state["route"]), ("blocked", "app-prepare"))
                    self.assertEqual(calls, ["appium_mobile_device_info"])
                    self.assertIsNone(state["next"])
                    self.assertEqual(state["result"]["action_state"], "not-sent")

    def test_shortened_expected_and_unrelated_parameter_do_not_satisfy_postcondition(self):
        from examples.explore_simulation import make_trial
        with tempfile.TemporaryDirectory() as temp:
            request = make_trial(Path(temp))
            for wrong in ("SIM", "详情显示", "查询员"):
                changed = dict(request, plans=[dict(request["plans"][0], expected=wrong)])
                self.assertIn("双评审", invoke("app-explore", changed).get("reason", ""))

    def test_published_step_passes_only_after_independent_business_read(self):
        from examples.explore_simulation import make_trial, drive
        with tempfile.TemporaryDirectory() as temp:
            request = make_trial(Path(temp))
            result, calls = drive(request)
            self.assertEqual(result["status"], "passed")
            self.assertEqual(result["verification"]["actual"], "SIM-A001")
            self.assertEqual(calls.count("appium_gesture"), 1)
            trace, _ = inspect_trace(temp, result["report"])
            self.assertEqual(trace["evidence_kind"], "simulated")

    def test_delayed_detail_rechecks_without_tapping_again(self):
        from examples.explore_simulation import make_trial, drive
        with tempfile.TemporaryDirectory() as temp:
            request = make_trial(Path(temp))
            request["plans"][0]["timeout_s"] = 30
            state, calls = drive(request, "delayed")
            self.assertEqual(state["status"], "passed")
            self.assertEqual(calls.count("appium_get_element_attribute"), 2)
            self.assertEqual(calls.count("appium_gesture"), 1)

    def test_mismatch_missing_ambiguous_and_delivery_errors_leave_inspectable_evidence(self):
        from examples.explore_simulation import make_trial, drive
        with tempfile.TemporaryDirectory() as temp:
            request = make_trial(Path(temp))
            for fault, status, value, delivery in (
                ("mismatch", "failed", "SIM-WRONG", "sent"),
                ("missing", "pending", None, "sent"),
                ("ambiguous", "pending", None, "not-sent"),
                ("permission", "pending", None, "uncertain"),
            ):
                with self.subTest(fault=fault):
                    state, _ = drive(request, fault)
                    self.assertEqual((state["status"], state["result"]["actual"], state["result"]["action_state"]),
                                     (status, value, delivery))
                    self.assertTrue(Path(state["report"]).is_file())
                    if fault == "missing":
                        resumed = invoke("app-explore", dict(request, attempt=state["attempt"], action="recheck"))
                        self.assertEqual(resumed["result"]["next"]["tool"], "mcp__appium_mcp__appium_get_page_source")
                        self.assertEqual(resumed["result"]["result"]["action_state"], "sent")
                    if fault == "permission":
                        self.assertEqual(state["route"], "app-prepare")
                        self.assertEqual(invoke("app-explore", dict(request, attempt=state["attempt"],
                                                                    action="recheck"))["status"], "invalid")

    def test_wrong_start_changed_expectation_stale_receipt_and_suggestion(self):
        from examples.explore_simulation import make_trial
        with tempfile.TemporaryDirectory() as temp:
            request = make_trial(Path(temp))
            wrong = dict(request, context={})
            self.assertEqual(invoke("app-explore", wrong)["result"]["route"], "app-prepare")
            changed = dict(request, plans=[dict(request["plans"][0], expected="SIM-WRONG")])
            self.assertIn("双评审", invoke("app-explore", changed)["reason"])
            state = invoke("app-explore", request)["result"]
            common = dict(request, attempt=state["attempt"])
            bad = dict(common, action="reply", tool=state["next"]["tool"], token="old", receipt={})
            self.assertEqual(invoke("app-explore", bad)["status"], "invalid")
            identity = dict(bad, token=state["next"]["token"], receipt={"structuredContent":{"serial":"SIM-01"}})
            state = invoke("app-explore", identity)["result"]
            proposed = invoke("app-explore", dict(common, action="propose", confirmed=True, model="模拟",
                              raw="订单 SIM-A001", simulation_response={"choices":[{"message":{"content":"查找订单行"}}]}))
            self.assertEqual(proposed["result"]["proposal"]["raw"], "订单 SIM-A001")
            self.assertEqual(proposed["result"]["proposal"]["suggestion"], "查找订单行")
            adjusted = invoke("app-explore", dict(common, action="refine", target=request["plans"][0]["target"]))
            self.assertNotEqual(adjusted["result"]["next"]["token"], state["next"]["token"])
