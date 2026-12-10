from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from examples.explore_simulation import make_trial, result_for
from p0.public import invoke


class ModuleTaskTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.product = self.root / "product"

    def explore(self, **body):
        result = invoke("app-ui-test", {"entry": "app-explore", "input": dict(root=str(self.root), **body)})
        self.assertEqual(result["status"], "returned", result.get("reason"))
        return result["result"]

    def goal(self):
        return self.explore(action="start_task", mode="goal", product_dir=str(self.product), module="站点",
                            device="SIM-01", sessionId="SIM-session",
                            cases=[dict(case_id="layout", title="查看城市频道", steps=[
                                dict(step="1", action="查看页面标题"), dict(step="2", action="进入搜索页")])])["task_id"]

    def test_goal_interrupted_after_capture_delivers_and_rebuilds_offline(self):
        task = self.goal()
        tree = '<hierarchy><node package="cn.example" text="城市频道"/></hierarchy>'
        event = dict(tree={"structuredContent": tree}, read=dict(attribute="text", elementUUID="label"),
                     read_receipt={"structuredContent": "城市频道"}, screenshot={"isError": True},
                     gaps=["截图服务断开"])
        self.explore(action="capture_step", task_id=task, case_id="layout", step="1", attempt_id="a", event=event)
        self.product.write_text("阻塞报告目录", encoding="utf-8")
        failed = self.explore(action="interrupt_task", task_id=task, reason="会话中断")
        self.assertEqual(failed["status"], "delivery_failed")
        self.product.unlink()
        report = invoke("app-report", {"root": str(self.root), "task_id": task})
        self.assertEqual(report["status"], "returned", report.get("reason"))
        html = Path(report["result"]["html"])
        self.assertTrue(html.is_relative_to(self.product / "report" / "站点"))
        for term in ("城市频道", "截图服务断开", "会话中断", "进入搜索页"):
            self.assertIn(term, html.read_text(encoding="utf-8"))
        again = self.explore(action="interrupt_task", task_id=task, reason="会话中断")
        self.assertEqual(again["html"], str(html))

    def test_published_receipts_return_html_on_last_reply(self):
        req = make_trial(self.root)
        task = self.explore(action="start_task", mode="published", product_dir=str(self.product), module="订单")
        req.update(task_id=task["task_id"])
        del req["root"]
        state = self.explore(**req)
        tapped = False
        while state.get("next"):
            call = state["next"]
            tool = call["tool"].split("__")[-1]
            if tool == "appium_screenshot":
                name = "computer-detail.png" if tapped else "computer-list.png"
                receipt = {"structuredContent": {"path": str(Path(__file__).resolve().parents[1] / "examples" / name)}}
            else:
                receipt = {"structuredContent": result_for(tool, call["arguments"], tapped, None)}
            tapped |= tool == "appium_gesture"
            state = self.explore(**dict(req, action="reply", token=call["token"], tool=call["tool"],
                                        attempt=state["attempt"], receipt=receipt))
        self.assertEqual(state["status"], "passed", state)
        html = Path(state["html"]).read_text(encoding="utf-8")
        self.assertIn("SIM-A001", html)
        self.assertIn(state["attempt"], html)

    def test_wrong_session_and_empty_evidence_cannot_support_case_review(self):
        task = self.goal()
        base = dict(root=str(self.root), task_id=task, case_id="layout")
        capture = dict(base, action="capture_step", step="1", attempt_id="empty")
        wrong = invoke("app-explore", dict(capture, event={"sessionId":"other"}))
        self.assertEqual(wrong["status"], "invalid")
        for step in ("1", "2"):
            self.assertEqual(invoke("app-explore", dict(capture, step=step, event={}))["status"], "returned")
        refs = [dict(step=s, attempt_id="empty") for s in ("1", "2")]
        reviewed = invoke("app-explore", dict(base, action="assess_case",
                              assessment=dict(status="passed", reason="无法复核", evidence=refs)))
        self.assertEqual(reviewed["status"], "invalid")

    def test_recording_is_closed_before_delivery_or_retained_as_interrupted(self):
        for interrupt in (True, False):
            task = self.goal()
            self.explore(action="recording", task_id=task, segment_id="video", event=dict(
                action="start", receipt={"structuredContent": "recording started"}))
            result = self.explore(action="finish_task", task_id=task)
            self.assertEqual((result["status"], result["segments"]), ("closing", ["video"]))
            if interrupt:
                result = self.explore(action="interrupt_task", task_id=task, reason="会话已断开")
                self.assertEqual(result["status"], "interrupted")
            else:
                result = self.explore(action="recording", task_id=task, segment_id="video",
                                      event=dict(action="stop", receipt={"isError": True}))
                self.assertEqual(result["status"], "completed")
            self.assertTrue(Path(result["html"]).is_file())

    def test_resume_verifies_same_device_and_preserves_first_session_observation(self):
        task = self.goal()
        def receipt(session, serial):
            return {"content":[{"type":"text","text":"ANDROID session created successfully with ID: " + session},
                {"type":"resource","resource":{"mimeType":"text/html",
                "uri":"ui://appium-mcp/session-dashboard/" + session,
                "text":"<label>UDID</label><value><code>" + serial + "</code></value>"}}]}
        self.explore(action="bind_session", task_id=task, sessionId="old", session_receipt=receipt("old", "SIM-01"))
        self.explore(action="capture_step", task_id=task, case_id="layout", step="1", attempt_id="a", event={})
        args = dict(root=str(self.root), task_id=task, action="resume_session", previous_sessionId="old", sessionId="new")
        self.assertEqual(invoke("app-explore", dict(args, session_receipt=receipt("new", "SIM-02")))["status"], "invalid")
        self.assertEqual(invoke("app-explore", dict(args, session_receipt=receipt("new", "SIM-01")))["status"], "returned")
        self.explore(action="capture_step", task_id=task, case_id="layout", step="1", attempt_id="b", event={})
        evidence = invoke("app-evidence", dict(root=str(self.root), task_id=task, case_id="layout", step="1"))
        self.assertEqual([r["identity"]["sessionId"] for r in evidence["result"]["cases"][0]["steps"][0]["attempts"]],
                         ["old", "new"])
