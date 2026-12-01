"""Independent host acceptance. Takes installed products and synthetic Web inputs explicitly."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys


def read(path):
    return json.loads(Path(path).read_bytes())


def save(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf8")


def web_review(scripts, candidate, dest):
    # This subprocess uses only the Web host's declared common authoring API.
    sys.path.insert(0, str(scripts))
    from clarification import apply_summary, respond, review, start_grill, summarize
    batch = read(candidate)
    questions = [dict(q, id=f"Q{i}", depends_on=[], options=["复用模拟订单", "每次新建订单"],
                      recommendation="复用模拟订单", rationale="模拟设备会恢复到订单列表",
                      example="SIM-A001", affected_checks=["详情编号"], target_paths=[])
                 for i, q in enumerate(batch["questions"], 1)]
    session = start_grill(batch, questions)
    if questions:
        session = respond(session, [dict(question_id=q["id"], decision="formal", updates=[],
                           actual_reply="[SIMULATED] SIM-A001 是有效模拟订单，恢复列表后复用；失效时重建模拟样例。")
                           for q in questions])
    session = summarize(session)
    confirmation = dict(confirmed=True, summary_id=session["summary"]["id"],
                        actual_reply="[SIMULATED] 同意按订单编号判断，并继续全文评审。")
    session = apply_summary(session, confirmation)
    final = dict(approved=True, content_version=session["batch"]["content_version"],
                 case_ids=[batch["cases"][0]["id"]], actual_reply="[SIMULATED] 同意本版操作、数据与详情预期。")
    session = review(session, final)
    assert session["batch"]["cases"][0]["review_status"] == "approved"
    save(dest, dict(origin="synthetic-offline", rules=confirmation, full=final, batch=session["batch"],
                    human_view=session["human_view"], loader=str(scripts / "clarification.py")))


def probe(app, web_proof, output):
    proof = read(web_proof)
    assert proof["origin"] == "synthetic-offline"
    web = Path(proof["host"])
    output.mkdir(parents=True, exist_ok=False)
    android = output / "Android"
    browser = output / "Web"
    android.mkdir()
    browser.mkdir()
    environment = dict(os.environ, CODEX_HOME=str(web), PYTHONUTF8="1", PYTHONNOUSERSITE="1", PYTHONPATH="")
    receipts = []

    def run(cwd, *args):
        command = [sys.executable, "-B", *map(str, args)]
        proc = subprocess.run(command, cwd=cwd, env=environment, capture_output=True, encoding="utf8")
        receipts.append(dict(cwd=str(cwd), command=command, exit=proc.returncode))
        if proc.returncode:
            raise ValueError(proc.stderr or proc.stdout)
        return proc.stdout

    def app_call(entry, request):
        request_path = android / f"req-{len(receipts):02}.json"
        save(request_path, request)
        reply = json.loads(run(app, "-m", "p0", "invoke", entry, "--request", request_path))
        save(request_path.with_suffix(".response.json"), reply)
        assert reply["status"] == "returned", reply
        return reply

    # Build fixtures using only the installed APP's examples and its own entry.
    fixture_code = ("import json,sys; from examples.prepare_simulation import make_request as prep; "
                    "from examples.computer_simulation import make_request as rec; "
                    "print(json.dumps([prep(sys.argv[1]),rec(sys.argv[1])]))")
    prep, recording = json.loads(run(app, "-c", fixture_code, android))
    app_call("app-prepare", prep)
    captured = app_call("app-record", recording)["result"]
    record = captured["recording"]
    app_call("app-record", dict(root=str(android), mode="computer", action="open", recording=record))
    routed = app_call("app-uitest", dict(platform="android", intent="把电脑录制转为功能用例",
                      input=dict(root=str(android), recording=record, annotations={
                          "1": dict(action="点按 SIM-A001 订单行", expected="详情显示 SIM-A001")})))
    case = routed["result"]["case"]
    original = android / case["steps"][0]["source"]
    assert original.is_file() and (android / record / "candidate.json").is_file()
    assert case["data"]["试点数据"] == "SIM-A001"
    # The simulated reviewer explicitly links the step to the existing named trial parameter.
    case["steps"][0]["data_refs"] = ["试点数据"]
    draft = app_call("test-case-authoring", dict(root=str(android), action="create", case=case))["result"]
    identity = dict(root=str(android), id=draft["id"], version=draft["version"])
    for action in ("confirm_rules", "confirm_full"):
        confirmed = app_call("test-case-authoring", dict(identity, action=action, reviewer="模拟评审员",
                             evidence_kind="simulated"))["result"]
    assert confirmed["state"] == "final" and len(confirmed["confirmations"]) == 2
    assert all(item["evidence_kind"] == "simulated" for item in confirmed["confirmations"])
    case_id = draft["id"]

    upstream = Path(proof["common"]["test-case-authoring"]["location"])
    assert upstream.parent == web / "skills"
    scripts = upstream / "scripts"
    rec = browser / "SIM-A001.ts"
    shutil.copy2(proof["recording"], rec)
    source = read(Path(proof["recording"]).parent / "interpretation.json")
    source["case_id"] = case_id  # Exercise an actual identity collision across the two asset roots.
    interpretation = browser / "interpretation.json"
    save(interpretation, source)
    web_case = browser / case_id
    run(browser, scripts / "authoring.py", "--recording", rec, "--interpretation", interpretation,
        "--output-dir", web_case)
    run(browser, Path(__file__).resolve(), "web-review", scripts, web_case / "candidate.json",
        web_case / "reviews.json")
    reviewed = read(web_case / "reviews.json")
    step = reviewed["batch"]["cases"][0]["steps"][0]
    data = {d["id"]:d["value"] for d in reviewed["batch"]["data"]}
    web_row = [1, step["operation"], [data[k] for k in step["data_refs"]], step["expected"][0]["text"]]
    app_step = confirmed["case"]["steps"][0]
    app_row = [1, app_step["action"], [case["data"][k] for k in app_step["data_refs"]], app_step["expected"]]
    assert web_row == app_row and step["lines"] == [2, 2]
    assert "SIM-A001" in rec.read_text(encoding="utf8").splitlines()[1]
    assert all(word in confirmed["review_text"] for word in (app_row[1], app_row[2][0], app_row[3]))
    assert all(word in reviewed["human_view"] for word in (web_row[1], web_row[2][0], web_row[3]))
    save(output / "proof.json", dict(origin="synthetic-offline", case_id=case_id, host=str(web),
         app_project=str(app), web_original=str(rec), web_original_sha256=hashlib.sha256(rec.read_bytes()).hexdigest(),
         app_original=str(original), app_original_sha256=hashlib.sha256(original.read_bytes()).hexdigest(),
         steps=dict(android=app_row, web=web_row), web_reviews=str(web_case / "reviews.json"),
         app_reviews=confirmed["confirmations"], app_upstream=routed["upstream"],
         web_upstream=proof["common"]["test-case-authoring"], commands=receipts, device_attempts=0))
    print(output / "proof.json")


if __name__ == "__main__":
    if sys.argv[1:2] == ["web-review"]:
        web_review(*map(Path, sys.argv[2:]))
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        for arg in ("app", "web-proof", "output"):
            parser.add_argument("--" + arg, type=Path, required=True)
        options = parser.parse_args()
        probe(options.app.resolve(), options.web_proof.resolve(), options.output.resolve())
