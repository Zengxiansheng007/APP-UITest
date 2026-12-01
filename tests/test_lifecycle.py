import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from p0.lifecycle import history, rollback, run, seed, uninstall, upgrade
from p0.replay import inspect_manifest
from p0.install import REQUIRED, install, read, save, sha


class LifecycleTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.host = Path(tmp.name)
        source = self.host/"source"
        for name in ("ui-test", "child", "test-case-authoring", "test-point-discovery", "archify", "test-grill-me"):
            entry = source/"skills"/name
            entry.mkdir(parents=True)
            (entry/"SKILL.md").write_text(f"---\nname: {name}\n---\n",encoding="utf8")
        self.package = source/"skills/child"
        (self.package/"go.py").write_text(
            "from pathlib import Path\nimport sys,time\n"
            "if len(sys.argv)>1:\n"
            "    flag=Path(sys.argv[1]); flag.write_text('started')\n"
            "    while not flag.with_suffix('.finish').exists(): time.sleep(.02)\n"
            "print('old')\n",encoding="utf8")
        self.old = seed(self.host,"web",source)

    def upgrade(self):
        (self.package/"go.py").write_text("print('new')\n",encoding="utf8")
        return upgrade(self.host,"web","child",self.package,"2")

    def test_inflight_cannot_lose_version_during_update(self):
        flag = self.host/"running"
        command = [sys.executable,"-B","-m","p0.lifecycle",str(self.host),"web","run","--script","go.py","child",str(flag)]
        worker = subprocess.Popen(command,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
        try:
            end = time.monotonic()+15
            while not flag.exists() and time.monotonic()<end and worker.poll() is None:
                time.sleep(.05)
            self.assertTrue(flag.is_file())
            with self.assertRaisesRegex(sqlite3.OperationalError,"locked"):
                self.upgrade()
        finally:
            flag.with_suffix(".finish").touch()
            output, errors = worker.communicate(timeout=15)
        self.assertEqual(worker.returncode,0,errors)
        receipt = json.loads(output)
        self.assertEqual((receipt["revision"],receipt["stdout"].strip()),(self.old["revision"],"old"))
        newer = self.upgrade()
        self.assertEqual(newer["entries"]["child"]["release_label"],"2")
        self.assertEqual(run(self.host,"web","child",[], "go.py")["stdout"].strip(),"new")
        self.assertEqual(run(self.host,"web","child",[], "go.py", self.old["revision"])["stdout"].strip(),"old")
        self.assertEqual(history(self.host,"web")["selected"],newer["revision"])
        rollback(self.host,"web",self.old["revision"])
        self.assertEqual(run(self.host,"web","child",[], "go.py")["stdout"].strip(),"old")

    def test_rollback_refuses_extra_entry_file_and_keeps_current_runnable(self):
        newer = self.upgrade()
        note = Path(self.old["path"]) / "skills/child/local-note.md"
        note.write_bytes(b"operator notes")
        with self.assertRaisesRegex(ValueError, "child"):
            rollback(self.host, "web", self.old["revision"])
        self.assertEqual(history(self.host, "web")["selected"], newer["revision"])
        self.assertEqual(run(self.host, "web", "child", [], "go.py")["stdout"].strip(), "new")
        self.assertEqual(note.read_bytes(), b"operator notes")

    def test_failed_upgrade_scoped_uninstall_and_foreign_files(self):
        raw = Path(self.old["path"])
        with self.assertRaisesRegex(ValueError,"包名称不符"):
            upgrade(self.host,"web","test-case-authoring",self.package,"2")
        self.assertEqual(history(self.host,"web")["revisions"],[self.old["revision"]])
        unrelated = raw/"skills/child/business.json"
        unrelated.write_text("retain")
        empty = raw/"operator-empty"
        empty.mkdir()
        modified = raw/"skills/child/SKILL.md"
        modified.write_text("local edit")
        result = uninstall(self.host,"web")
        self.assertIn(str(modified),result["changed_files_preserved"])
        self.assertTrue(empty.is_dir())
        self.assertEqual(unrelated.read_text(),"retain")
        self.assertFalse((raw/"skills/child/go.py").exists())

    def test_archived_manifest_and_unknown_schema_are_read_only(self):
        path = self.host/"manifest.json"
        script = self.host/"fixed.py"
        script.write_text("raise RuntimeError('must never import')")
        legacy = dict(review_id="A",version=1,script_sha256=sha(script))
        for schema in ({},{"schema":"app.fixed.v1"}):
            path.write_text(json.dumps(dict(legacy,**schema)))
            self.assertEqual(inspect_manifest(path)["script_sha256"], legacy["script_sha256"])
        path.write_text(json.dumps(dict(legacy,schema="unsupported.v2")))
        with self.assertRaisesRegex(ValueError,"unsupported.v2"):
            inspect_manifest(path)

    def test_uninstall_locked_file_is_inactive_and_retryable(self):
        elsewhere = self.host / "business.json"
        elsewhere.write_text("preserve")
        original = Path.unlink
        calls = []
        def fail_second(path, *args, **kwargs):
            calls.append(path)
            if len(calls) == 2:
                raise PermissionError("synthetic Windows file lock")
            return original(path, *args, **kwargs)
        with patch.object(Path,"unlink",fail_second), self.assertRaises(PermissionError):
            uninstall(self.host,"web")
        self.assertFalse(calls[0].exists())
        with self.assertRaisesRegex(ValueError,"未安装"):
            run(self.host,"web","child",[], "go.py")
        with self.assertRaisesRegex(ValueError,"卸载清理"):
            seed(self.host,"web",self.host/"source")
        self.assertTrue(uninstall(self.host,"web")["uninstalled"])
        self.assertEqual(elsewhere.read_text(),"preserve")

    def test_cross_call_exploration_and_review_remain_on_starting_revision(self):
        from examples.explore_simulation import make_trial
        source = self.host/"source/skills"
        for name, required in REQUIRED.items():
            for rel in required:
                file = source/name/rel
                file.parent.mkdir(exist_ok=True)
                file.write_text("def render_formal_human_view(request): return {'markdown': 'fixture'}")
        installation = install(self.host/"app-source", source)
        initial = seed(self.host,"app",installation)
        trial = self.host/"trial"
        begin = make_trial(trial)
        path = self.host/"request.json"
        def invoke(entry, body, **options):
            save(path, body)
            receipt = run(self.host,"app",entry,["--request",str(path)],**options)
            self.assertEqual(receipt["exit"],0,receipt)
            return receipt["revision"], json.loads(receipt["stdout"])["result"]
        old, exploring = invoke("app-uitest",dict(intent="探索",input=begin))
        case = read(installation/"examples/handwritten-simulated.json")
        rev, review = invoke("test-case-authoring",dict(action="create",root=str(trial),case=case))
        self.assertEqual(rev,old)
        package = installation/".agents/skills/app-explore"
        newer = upgrade(self.host,"app","app-explore",package,"2-sim")
        reply = dict(begin, action="reply",attempt=exploring["attempt"],token=exploring["next"]["token"],
                     tool=exploring["next"]["tool"],receipt={"structuredContent":{"serial":"SIM-01"}})
        resumed, state = invoke("app-uitest",dict(intent="探索",input=reply))
        self.assertEqual((resumed,state["status"]),(old,"running"))
        self.assertNotEqual(state["next"]["token"],exploring["next"]["token"])
        with self.assertRaisesRegex(ValueError,old):
            invoke("app-explore",reply,revision=newer["revision"])
        identity = dict(root=str(trial),id=review["id"],version=1,reviewer="模拟",evidence_kind="simulated")
        rev, rules = invoke("app-uitest",dict(intent="规则评审",input=dict(identity,action="confirm_rules")))
        self.assertEqual((rev,rules["state"]),(old,"rules_confirmed"))
        rev, full = invoke("test-case-authoring",dict(identity,action="confirm_full"))
        self.assertEqual((rev,full["state"]),(old,"final"))
        self.assertEqual(history(self.host,"app")["selected"],newer["revision"])
        stopped = uninstall(self.host,"app")["stopped"]
        self.assertEqual(stopped,[dict(identity=exploring["attempt"],revision=initial["revision"])])
        self.assertTrue(Path(state["report"]).is_file())
        seed(self.host,"app",installation)
        with self.assertRaisesRegex(ValueError,"已停止"):
            invoke("app-explore",reply)
        _, archived = invoke("test-case-authoring",dict(identity,action="open"))
        self.assertEqual(archived["state"],"final")
        uninstall(self.host,"app")
