"""Exercise module archives and portable step navigation through the public entry."""
import hashlib
import json
from pathlib import Path
import shutil
import struct
import tempfile
import unittest
import zlib

from p0.public import invoke


def png(color):
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)) +
            chunk(b"IDAT", zlib.compress(b"\x00" + bytes(color))) + chunk(b"IEND", b""))


class ModuleReportTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.product = self.root / "产品"
        self.request = dict(root=str(self.root), task_id="station-01")
        folder = self.root / "tasks" / self.request["task_id"]
        folder.mkdir(parents=True)
        def observation(name, value, color):
            raw = png(color)
            image = folder / f"{name}.png"
            image.write_bytes(raw)
            return dict(attempt_id=name, actual=value, images=[dict(path=image.name,
                        sha256=hashlib.sha256(raw).hexdigest(), role="assertion", moment="result")])
        step1 = dict(step="1", action="打开首页 <strong>", expected=None,
                     attempts=[observation("首次", "成都市", (251,12,0)),
                               observation("复试", "泸州市", (18,200,0))])
        step2 = dict(step="2", action="打开搜索", expected="搜索结果", attempts=[
            dict(attempt_id="断开", actual="泸州市", evidence_gaps=["截图缺失：设备离线"])])
        self.manifest = dict(task_id="station-01", module="站点", product_dir=str(self.product),
            status="interrupted", reason="断开连接", last_position={"step":2},
            cases=[dict(case_id="P0-01", title="城市频道", version="v2", steps=[step1,step2]),
                   dict(case_id="P0-02", title="搜索", version="v3a", steps=[
                       dict(step="1",action="到搜索页",expected="显示搜索栏",attempts=[])])])
        self.manifest_path = folder / "task.json"
        self.manifest_path.write_text(json.dumps(self.manifest), encoding="utf8")

    def result(self, request):
        response = invoke("app-report", request)
        self.assertEqual(response["status"], "returned", response)
        return Path(response["result"]["html"])

    def rebuild(self):
        self.manifest_path.write_text(json.dumps(self.manifest), encoding="utf8")
        return self.result(self.request).read_text(encoding="utf8")

    def test_matrix_keeps_verbatim_expected(self):
        self.manifest["cases"][0]["steps"][0]["expected"] = "甲  乙\n\n原文 <&>\n甲  乙\n"
        matrix = self.rebuild().split('<section class="matrix">', 1)[1].split("</table>", 1)[0]
        self.assertIn(">甲  乙\n\n原文 &lt;&amp;&gt;\n甲  乙\n</td>", matrix)

    def test_overview_photos_follow_observation_moment(self):
        step = self.manifest["cases"][0]["steps"][0]
        before, after = (obs["images"][0] for obs in step["attempts"])
        before.update(moment="before", role="assertion")
        after.update(moment="result", role="context")
        obs = dict(attempt_id="切市", images=[before, after], actual="泸州市")
        step["attempts"] = [obs]
        for moment, selected, caption in (("result", 1, "操作结果"), ("before", 0, "操作前")):
            with self.subTest(moment=moment):
                obs["moment"] = moment
                doc = self.rebuild()
                for section in ("conclusion", "matrix"):
                    overview = doc.split(f'<section class="{section}">', 1)[1].split("</section>", 1)[0]
                    self.assertIn(f'data-source="0,0,{selected}"', overview)
                    self.assertRegex(overview, f"<figcaption>[^<]*{caption}[^<]*</figcaption>")

    def recording_fixture(self):
        def ref(name, body):
            (self.manifest_path.parent / name).write_bytes(body)
            return dict(path=name, sha256=hashlib.sha256(body).hexdigest())
        identity = dict(task_id="station-01", sessionId="session", device="device")
        video = ref("capture.mp4", b"fixture recording")
        self.manifest["recordings"] = {"录屏一": dict(identity=identity, status="saved",
            started_at="2026-12-10T08:00:00+00:00", stopped_at="2026-12-10T08:03:00+00:00",
            start_receipt=ref("start.json", b"{}"), stop_receipt=ref("stop.json", b"{}"),
            video=dict(video, coverage_start_s=0, coverage_end_s=30))}
        obs = self.manifest["cases"][0]["steps"][1]["attempts"][0]
        obs.update(identity=identity, observed_at="2026-12-10T08:01:00+00:00")
        return obs, video

    def test_associated_video_with_or_without_other_step_photo(self):
        obs, video = self.recording_fixture()
        obs["artifacts"] = {"video": video}
        for other_photos in (True, False):
            with self.subTest(other_photos=other_photos):
                if not other_photos:
                    self.manifest["cases"][0]["steps"][0]["attempts"] = []
                sections = self.rebuild().split('<section class="conclusion">')[1:]
                self.assertIn("capture.mp4", sections[0].split("</section>", 1)[0])
                self.assertNotIn("capture.mp4", sections[1].split("</section>", 1)[0])

    def test_video_entry_identifies_unverified_step_coverage(self):
        obs, video = self.recording_fixture()
        for basis in ("仅主机同期", "已关联文件", "短片估算"):
            with self.subTest(basis=basis):
                obs["artifacts"] = {"video": video} if basis == "已关联文件" else {}
                if basis == "短片估算":
                    segment = self.manifest["recordings"]["录屏一"]
                    segment.update(stopped_at="2026-12-10T08:00:10+00:00")
                    segment["video"]["coverage_end_s"] = 10
                    obs["observed_at"] = "2026-12-10T08:00:04+00:00"
                doc = self.rebuild()
                overview = doc.split('<section class="conclusion">', 1)[1].split("</section>", 1)[0]
                self.assertRegex(overview, r'capture\.mp4[^"]*">[^<]*该步骤的录像覆盖未核实[^<]*</a>')
                if basis != "仅主机同期":
                    self.assertRegex(doc, r'原始录像[^<]*该步骤的录像覆盖未核实[^<]*</a>')
        obs["identity"] = dict(obs["identity"], sessionId="另一会话")
        overview = self.rebuild().split('<section class="conclusion">', 1)[1].split("</section>", 1)[0]
        self.assertNotIn("capture.mp4", overview)

    def test_archive_group_rebuild_and_independent_retest(self):
        archive = self.result(self.request)
        self.assertEqual(self.product / "report/站点", archive.parent)
        doc = archive.read_text(encoding="utf8")
        for literal in ("P0-02","v3a","&lt;strong&gt;","未执行","断开连接","设备离线","泸州市","成都市"):
            self.assertIn(literal, doc)
        self.assertNotIn("data:image", doc)
        self.assertEqual(self.result(self.request),archive)
        retry_folder = self.manifest_path.parent.with_name("retest")
        shutil.copytree(self.manifest_path.parent, retry_folder)
        (retry_folder/"task.json").write_text(json.dumps(dict(self.manifest, task_id="retest")), encoding="utf8")
        retest = self.result(dict(self.request, task_id="retest"))
        self.assertNotEqual(retest, archive)
        self.assertEqual({retest,archive}, set(archive.parent.glob("*.html")))
        for change in (dict(module=None),dict(module=".."),dict(product_dir=None)):
            self.manifest_path.write_text(json.dumps(dict(self.manifest,**change)),encoding="utf8")
            self.assertEqual(invoke("app-report",self.request)["status"],"invalid")

    def test_running_rebuild_is_replaced_on_finish_and_protects_unrelated_file(self):
        self.manifest["status"] = "running"
        self.manifest_path.write_text(json.dumps(self.manifest), encoding="utf8")
        archive = self.result(self.request)
        self.assertIn("进行中", archive.read_text(encoding="utf8"))
        self.manifest["status"] = "completed"
        self.manifest_path.write_text(json.dumps(self.manifest), encoding="utf8")
        self.assertEqual(self.result(self.request), archive)
        self.assertIn("已收尾", archive.read_text(encoding="utf8"))
        archive.write_text("用户文档", encoding="utf8")
        self.assertEqual(invoke("app-report", self.request)["status"], "invalid")
        self.assertEqual(archive.read_text(encoding="utf8"), "用户文档")

    def test_offline_export_and_browser(self):
        title = "从已投放市切到未投放市后，展示兜底且不沿用起始市专属内容"
        self.manifest["cases"][1]["title"] = title
        self.manifest_path.write_text(json.dumps(self.manifest), encoding="utf8")
        archive = self.result(self.request)
        self.assertIn(f"<h3>{title}</h3>", archive.read_text(encoding="utf8"))
        exported = self.result(dict(action="export", archive_html=str(archive), output=str(self.root/"分享.html")))
        empty = self.root/"empty"
        empty.mkdir()
        lone = empty/"report.html"
        shutil.copyfile(exported,lone)
        shutil.rmtree(archive.parent)
        shutil.rmtree(self.manifest_path.parent)
        doc = lone.read_text(encoding="utf8")
        self.assertNotIn('src="assets/',doc)
        self.assertEqual(doc.count('src="data:image/png;base64,'),2)
        self.assertNotIn('href="file:',doc)
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            self.skipTest("浏览器交互测试需本地 Playwright")
        with sync_playwright() as playwright:
            options = {}
            if chrome := shutil.which("chrome") or shutil.which("chromium"):
                options["executable_path"] = chrome
            elif not Path(playwright.chromium.executable_path).exists():
                self.skipTest("浏览器交互测试需本地 Chromium")
            browser = playwright.chromium.launch(**options)
            try:
                context = browser.new_context(offline=True)
                page = context.new_page()
                network = []
                page.on("request",lambda req:network.append(req.url))
                page.goto(lone.as_uri())
                self.assertEqual(page.locator(".case:visible").count(), 2)
                case = page.locator("#case-1")
                current = case.locator(".attempt:visible")
                case.locator(".inspect").first.click()
                self.assertIn("成都市",current.inner_text())
                self.assertEqual(case.locator(".matrix tbody tr").count(), 2)
                hero = case.locator(".conclusion .preview img")
                hero.scroll_into_view_if_needed()
                page.wait_for_function("document.querySelector('#case-1 .conclusion img').naturalWidth > 0")
                case.locator(".matrix .preview").scroll_into_view_if_needed()
                page.wait_for_function("document.querySelector('#case-1 .matrix img').naturalWidth > 0")
                self.assertEqual(hero.evaluate("(img)=>getComputedStyle(img).objectFit"), "contain")
                self.assertEqual(hero.get_attribute("src"), case.locator(".matrix .preview img").get_attribute("src"))
                case.locator(".inspect").last.click()
                self.assertIn("设备离线",current.inner_text())
                case.locator(".inspect").first.click()
                first = current.locator("img").get_attribute("src")
                case.locator(".attempt-choice").select_option(label="复试")
                self.assertIn("泸州市",current.inner_text())
                second = current.locator("img").get_attribute("src")
                self.assertNotEqual(first, second)
                current.locator("button.zoom").click()
                self.assertTrue(page.locator("dialog").is_visible())
                self.assertEqual(page.locator("dialog img").get_attribute("src"),second)
                self.assertEqual(page.locator("dialog img").evaluate("(img)=>img.naturalWidth"),1)
                page.get_by_text("关闭大图").click()
                case.locator(".step-choice").select_option("1")
                self.assertIn("截图缺失：设备离线",current.inner_text())
                self.assertFalse(current.locator("img").count())
                page.locator("#query").fill("后，展示兜底 v3a")
                self.assertEqual(page.locator(".case:visible").count(), 1)
                self.assertEqual(page.locator(".directory nav a:visible span").inner_text(), title)
                page.locator(".directory nav a:visible").click()
                self.assertEqual(page.evaluate("location.hash"), "#case-2")
                other = page.locator("#case-2")
                self.assertEqual(other.locator(".conclusion h3").inner_text(), title)
                other.locator(".inspect").click()
                self.assertIn("未执行",other.locator(".step:visible").inner_text())
                page.locator("#query").fill("未匹配的编号")
                self.assertTrue(page.locator("#empty").is_visible())
                page.locator("#reset").click()
                self.assertEqual(page.locator(".case:visible").count(), 2)
                self.assertEqual(case.locator(".step-choice").input_value(), "1")
                self.assertTrue(all(url == lone.as_uri() or url.startswith("data:") for url in network), network)
            finally:
                browser.close()

    def test_existing_attempts_replay_archive_and_historical_read(self):
        folder = self.root/"replays"/"replay1"
        folder.mkdir(parents=True)
        reviewed = dict(action="切换站点", expected="泸州市")
        plan = dict(read={"class":"Field"}, attribute="text", expected="泸州市")
        def result(filename, actual):
            tree = f'<hierarchy><node package="app" class="Field" text="{actual}"/></hierarchy>'
            (folder/filename).write_text(tree, encoding="utf8")
            return dict(evidence=filename, actual=actual, action_state="sent")
        step = dict(index=1, plan=plan,result=result("latest.xml","泸州市"), attempts=[
            dict(plan=plan,result=result("first.xml","成都市"))])
        raw = dict(review_id="case-1",version=1,pilot={"package":"app"},
                   case=dict(title="站点",steps=[reviewed]),steps=[step])
        (folder/"report.json").write_text(json.dumps(raw),encoding="utf8")
        ref = dict(kind="replay",attempt="replay1",review_id="case-1",version=1)
        request = dict(root=str(self.root),module="站点",product_dir=str(self.product))
        path = self.result(dict(request,**ref))
        self.assertEqual(path.parent,self.product/"report"/"站点")
        for alias in (dict(case_id="not-case-1"), dict(case_version=2)):
            self.assertEqual(invoke("app-report", dict(request, attempts=[dict(ref, **alias)]))["status"], "invalid")
        doc = path.read_text(encoding="utf8")
        for part in ("成都市","泸州市","业务不符","业务通过","读数 1", (folder/"first.xml").as_uri()):
            self.assertIn(part,doc)
        self.assertEqual(self.result(dict(request,task_id="replay1",attempts=[ref])),path)
        reading = invoke("app-verify",dict(root=str(self.root),step=1,reading=1,**ref))
        self.assertEqual(reading["result"]["actual"],"成都市")
        self.assertEqual(invoke("app-verify",dict(root=str(self.root),step=1,reading=2,**ref))["status"],"invalid")

if __name__ == "__main__":
    unittest.main()
