"""ISO-04/05 exercise for an offline installed Web baseline and four local upstream snapshots."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

from p0.install import DEPENDENCIES, IGNORE, install, inventory, read, save, sha
from p0.lifecycle import check, fingerprint, record, rollback, run, seed, transaction, uninstall, upgrade
from coexistence_probe import probe as compare_cases


def probe(output, web_proof, upstream, alternates, pilot, ffmpeg):
    output = output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    host = output / "host"
    evidence = dict(origin="synthetic-offline", device_attempts=0, phases={}, sources={})
    def checkpoint(phase, value):
        evidence["phases"][phase] = value
        save(output / "proof.json", evidence)
        print(phase, flush=True)

    app_install = install(output / "source-app", upstream)
    a = seed(host, "app", app_install)
    wr = read(web_proof)
    source_web = Path(wr["host"])
    source = output / "source-web"
    shutil.copytree(source_web / "skills", source / "skills", ignore=IGNORE)
    for name, src in alternates.items():
        folder = source / "skills" / name
        shutil.rmtree(folder)
        shutil.copytree(src, folder, ignore=IGNORE)
        evidence["sources"][name] = dict(source=str(src), sha256=fingerprint(inventory(folder, folder)))
    w = seed(host, "web", source)
    app, web = Path(a["path"]), Path(w["path"])
    for name in alternates:
        assert a["entries"][name]["version"] != w["entries"][name]["version"], name
    checkpoint("separate_locks", dict(app=a, web=w))
    case_proof = output / "web.input.json"
    wr["host"] = str(web)
    for name in alternates:
        wr["common"][name] = dict(w["entries"][name], location=str(web / w["entries"][name]["path"]))
    save(case_proof, wr)
    compare_cases(app, case_proof, output / "cases")
    checked = read(output / "cases/proof.json")
    checkpoint("two_reviews_and_four_columns", checked)
    assets = inventory(output / "cases", output)
    def protected_files(root):
        return fingerprint(inventory(root,root))
    web_before = protected_files(web)
    package = output / "app-script-build"
    shutil.copytree(app / ".agents/skills/app-script-build", package)
    code = (app / "p0/build_entry.py").read_text(encoding="utf8").replace('return dict(script=str(script)', 'return dict(producer="sim-build-2", script=str(script)')
    (package / "entry.py").write_text(code, encoding="utf8")
    newer = upgrade(host, "app", "app-script-build", package, "1.1.1-sim")
    active = Path(newer["path"])
    assert protected_files(web) == web_before
    old_files, new_files = inventory(app,app), inventory(active,active)
    changed = sorted(path for path in old_files.keys() | new_files.keys() if old_files.get(path) != new_files.get(path))
    assert set(changed) == {"p0/build_entry.py","p0/install-lock.json","p0/release.json"}, changed
    checkpoint("app_updated", dict(revision=newer["revision"], changed=changed, unchanged_web=web_before))

    history = read(pilot / "simulation-result.json")
    def app_call(entry, body, success=True):
        request = output / "request.json"
        save(request, body)
        invocation = run(host, "app", entry, ["--request", str(request)])
        assert (invocation["exit"] == 0) == success, invocation
        return json.loads(invocation["stdout"])
    def inspect(path, success=True):
        return app_call("app-replay", dict(action="inspect_manifest", manifest=str(path)), success)
    old_manifest = Path(history["script"]).with_name("manifest.json")
    assert inspect(old_manifest)["result"]["script_sha256"] == history["script_sha256"]
    previous = history["replays"][0]
    archived = app_call("app-report", dict(root=str(pilot), kind="replay", attempt=previous["attempt"],
                         output=str(output/"historical-report.html"), **history["case"]))
    assert archived["result"]["status"] == previous["status"]
    assert len(list((pilot/"replays").glob("*/report.json"))) == len(history["replays"])
    # Generate a fresh synthetic exploration and freeze once using the upgraded producer.
    scenario = """import sys,json
from examples.pilot_simulation import Pilot
p=Pilot(sys.argv[1],sys.argv[2])
computer,_,finger=p.capture()
candidate=p.call('test-case-authoring', action='transcribe',branch='android-appium',mode='finger',
                 video=finger['video'],touch=finger['touch'],ffmpeg=p.ffmpeg)
trace=p.release_and_explore(computer['recording'],candidate['candidate_paths'][0])
release=p.call('app-handoff',action='open')['handoff']
identity=dict(review_id=release['review_id'],version=release['version'],attempt=trace['attempt'])
checked=p.call('app-script-build',action='inspect',**identity)
frozen=p.call('app-script-build',action='freeze',approvals=['模拟复核订单号与控件树'],reviewed_bindings=checked['bindings'],**identity)
assert frozen['producer']=='sim-build-2'
print(json.dumps(frozen))
"""
    env = dict(os.environ, PYTHONPATH="", PYTHONUTF8="1", CODEX_HOME=str(active))
    new_pilot = output / "trial"
    proc = subprocess.run([sys.executable, "-B", "-s", "-c", scenario, str(new_pilot), str(ffmpeg)], cwd=active,
                          env=env, capture_output=True, encoding="utf8")
    if proc.returncode:
        raise ValueError(proc.stderr)
    frozen = json.loads(proc.stdout)
    assert inspect(frozen["manifest"])["result"]["script_sha256"] == frozen["script_sha256"]
    bad = output / "unsupported.json"
    save(bad, dict(read(Path(frozen["manifest"])), schema="app.fixed.v99"))
    incompatible = inspect(bad, False)
    assert "app.fixed.v99" in incompatible["reason"]
    checkpoint("replay_compatibility", dict(archived=str(old_manifest), new=frozen, incompatible=incompatible,
                                           historical_report=archived["result"]["html"]))
    assert rollback(host, "app", a["revision"])["revision"] == a["revision"]
    assert inspect(frozen["manifest"])["result"]["script_sha256"] == frozen["script_sha256"]
    app_before = protected_files(app)
    wpackage = output / "script-build"
    shutil.copytree(web / "skills/script-build", wpackage)
    with (wpackage / "SKILL.md").open("a", encoding="utf8") as guide:
        guide.write("\nOffline compatibility exercise, revision 2.\n")
    compiler = wpackage / "scripts/compile_project_case.py"
    original = compiler.read_text(encoding="utf8")
    before = '    parser.add_argument("--project",'
    assert before in original
    compiler.write_text(original.replace(before, '    parser.add_argument("--version", action="version", version="2-sim")\n' + before), encoding="utf8")
    wnew = upgrade(host, "web", "script-build", wpackage, "2-sim")
    web2 = Path(wnew["path"])
    representative = run(host, "web", "ui-test", ["--suite", str(web2/"skills/ui-test"), "resolve", "script-build"], "scripts/ui_test_suite.py")
    assert representative["exit"] == 0 and json.loads(representative["stdout"])["skill"] == str(web2/"skills/script-build")
    version = run(host,"web","script-build",["--version"],"scripts/compile_project_case.py")
    assert version["exit"] == 0 and version["stdout"].strip() == "2-sim", version
    assert protected_files(app) == app_before
    rollback(host, "web", w["revision"])
    assert protected_files(web) == web_before
    checkpoint("web_updated_and_rolled_back", dict(upgrade=wnew["revision"], rollback=w["revision"], unchanged_app=app_before,
                                                  command=representative, compiler=version))

    # A deliberately changed short-name default and a missing APP dependency cannot rebind the Web or APP.
    dummy = output/"default/skills/test-case-authoring/SKILL.md"
    dummy.parent.mkdir(parents=True)
    dummy.write_text("poisoned simulation default", encoding="utf8")
    os.environ["CODEX_HOME"] = str(output/"default")
    with transaction(host,"web") as (base, db):
        root, files, entries = record(db,base,w["revision"])
        web_bindings = {k:check(root,files,entries,k) for k in DEPENDENCIES}
    missing = app/"private/upstream/archify/SKILL.md"
    prd = output/"PRD.md"
    prd.write_text("模拟订单列表中点击订单行后显示该订单编号。",encoding="utf8")
    discovery = app_call("test-point-discovery",dict(prd=str(prd)))
    assert discovery["result"]["status"] == "needs_outline"
    web_discovery = run(host,"web","test-point-discovery",["--help"],"scripts/read_xmind.py")
    assert web_discovery["exit"] == 0, web_discovery
    original = missing.read_bytes()
    missing.unlink()
    try:
        try:
            run(host,"app","test-point-discovery",[])
        except ValueError as exc:
            diagnostic = str(exc)
            assert "archify" in diagnostic and str(missing.parent) in diagnostic
        else:
            raise AssertionError("missing transitive dependency accepted")
        unaffected = app_call("test-case-authoring",dict(root=str(output/"cases/Android"),action="open",
                              id=checked["case_id"],version=1))
        assert unaffected["status"] == "returned"
        web_check = run(host,"web","test-case-authoring",["--help"],"scripts/authoring.py")
        assert web_check["exit"] == 0
    finally:
        missing.write_bytes(original)
    checkpoint("scoped_diagnostics",dict(diagnostic=diagnostic, app=unaffected["upstream"],web=web_bindings,
                                         app_discovery=discovery["upstream"], web_discovery=web_discovery))
    sentinel = app/"operator-data.txt"
    sentinel.write_text("keep")
    uninstall(host,"app")
    assert sentinel.is_file() and not (app/"p0/release.json").exists()
    assert protected_files(web) == web_before
    assert run(host,"web","ui-test",["--suite", str(web/"skills/ui-test"),"catalog"],"scripts/ui_test_suite.py")["exit"] == 0
    restored = seed(host,"app",app_install)
    restored_dir = Path(restored["path"])
    restored_digest = protected_files(restored_dir)
    uninstall(host,"web")
    assert not (web/"skills/ui-test/SKILL.md").exists()
    assert protected_files(restored_dir) == restored_digest
    assert inspect(frozen["manifest"])["result"]["script_sha256"] == frozen["script_sha256"]
    uninstall(host,"app")
    assert assets == inventory(output/"cases",output)
    checkpoint("uninstalled",dict(preserved=fingerprint(assets), operator_file=str(sentinel), retained_html=sha(output/"historical-report.html")))
    return output/"proof.json"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("output","web-proof","upstream","pilot","ffmpeg","alternates"):
        parser.add_argument("--"+name, type=Path, required=True)
    args = vars(parser.parse_args())
    args["alternates"] = read(args["alternates"])
    print(probe(**{k:v.resolve() if isinstance(v,Path) else v for k,v in args.items()}))
