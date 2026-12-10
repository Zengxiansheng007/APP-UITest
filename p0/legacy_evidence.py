"""Adapt original exploration and replay observations for module evidence and reporting."""
import hashlib
import json
from pathlib import Path

from . import evidence_entry, verify_entry


ARTIFACTS = {"before": "操作前控件树", "evidence": "操作后控件树", "screenshot": "现场截图",
             "before_screenshot": "操作前现场截图", "actual": "记录实际值", "result": "执行结果"}


def legacy_observation(row, verdict, attempt, report):
    images = []
    for field, role, moment in (("before_screenshot", "context", "before"), ("screenshot", "context", "result")):
        path = row["artifacts"].get(field)
        if path:
            images.append(dict(original=path, display_path=path, sha256=row["sha256"][field], role=role, moment=moment,
                               decision="keep", reason="本次步骤的原始现场"))
    gaps = [ARTIFACTS.get(k,k) + "缺失" for k in row["missing"]]
    if not row["artifacts"].get("screenshot"):
        reason = (row["result"].get("image_gaps") or {}).get("screenshot") or "该次尝试没有结果图"
        gaps.append("截图缺失：" + str(reason))
    artifacts = {k:dict(path=v) for k,v in row["artifacts"].items() if v and k in ("before", "evidence")}
    artifacts["report"] = dict(path=report)
    return dict(attempt_id=attempt, actual=verdict["actual"] if verdict["actual"] is not None else row["actual"],
                expected=verdict["expected"], business_status=verdict.get("business_status", verdict["status"]),
                business_reason=verdict["reason"], evidence_gaps=gaps, images=images, artifacts=artifacts,
                action_state=row["result"].get("action_state"), source=row.get("source"), recapture=row["result"].get("recapture_rounds"))


def legacy_sources(obs, row, evidence, raw):
    folder = Path(evidence["report"]).parent
    first = row["result"].get("first_call")
    last = row["result"].get("last_call")
    for number, call in enumerate(raw.get("calls", []), 1):
        if first is not None and last is not None and not first <= number <= last:
            continue
        if call.get("step") != row["index"] or not call.get("receipt_file"):
            continue
        name = call["receipt_file"]
        path = evidence_entry.artifact(folder, name, (".json",))
        if path and hashlib.sha256(Path(path).read_bytes()).hexdigest() == call.get("receipt_sha256"):
            obs["artifacts"][name] = dict(path=path, source=call.get("source"),
                phase=call.get("phase"), observed_at=call.get("observed_at"), scope="本次观察" if first else "本步骤历次调用")
        else:
            obs["evidence_gaps"].append(f"步骤回执缺失或已变化：{name}")
    fault = row["result"].get("fault_observation") or {}
    if fault:
        for key, suffix, digest in [("tree", ".xml", "tree_sha256"), ("screenshot", ".png", "sha256")]:
            path = evidence_entry.artifact(folder, fault.get(key), (suffix,))
            if not path or hashlib.sha256(Path(path).read_bytes()).hexdigest() != fault.get(digest):
                obs["evidence_gaps"].append("异常现场缺少" + ("截图" if key == "screenshot" else "控件树"))
            elif key == "tree":
                obs["artifacts"]["异常控件树"] = dict(path=path, observed_at=fault.get("observed_at"))
            else:
                obs["images"].append(dict(original=path, display_path=path, sha256=fault[digest], role="context",
                    moment=fault.get("moment", "failure"), decision="keep", reason="异常后的独立现场"))
    if row["index"] == 1 and evidence.get("start_screenshot"):
        path = evidence["start_screenshot"]
        obs["images"].append(dict(original=path, display_path=path, sha256=hashlib.sha256(Path(path).read_bytes()).hexdigest(),
            role="context", moment="start", decision="keep", reason="本次尝试绑定起点"))


def merge_attempts(index, root, references, allow_new):
    for ref in references:
        query = {key:ref[key] for key in ("kind", "attempt", "review_id", "version")}
        query["root"] = str(root)
        evidence = evidence_entry.run(query)
        identity = evidence["review_id"], evidence["version"]
        if (ref.get("case_id", identity[0]), ref.get("case_version", identity[1])) != identity:
            raise ValueError("尝试别名与原报告的用例或版本不符")
        case = next((c for c in index["cases"] if (c["case_id"], c.get("version")) == identity), None)
        raw = json.loads(Path(evidence["report"]).read_bytes())
        reviewed = (raw["review"] if ref["kind"] == "exploration" else raw)["case"]
        if case is None:
            if not allow_new:
                raise ValueError("尝试与任务的用例身份不一致")
            case = dict(case_id=identity[0], version=identity[1], title=reviewed.get("title", identity[0]),
                        preconditions=reviewed.get("preconditions"), steps=[
                            dict(step=str(i), action=s["action"], expected=s.get("expected"), attempts=[])
                            for i,s in enumerate(reviewed["steps"], 1)])
            index["cases"].append(case)
        by_step = {str(step["step"]):step for step in case["steps"]}
        for row in evidence["steps"]:
            if not row.get("source"):
                continue
            step = by_step[str(row["index"])]
            for reading in range(1, row.get("historical_count", 0) + 2):
                selection = dict(query, step=row["index"])
                current = row
                attempt = ref["attempt"]
                if reading <= row.get("historical_count", 0):
                    selection["reading"] = reading
                    current = evidence_entry.run(selection)["steps"][0]
                    attempt += f" · 读数 {reading}"
                verdict = verify_entry.run(selection)
                obs = legacy_observation(current, verdict, attempt, evidence["report"])
                result = current["result"]
                obs.update(observed_at=result.get("observed_at") or (result.get("fault_observation") or {}).get("observed_at"),
                           evidence_kind=evidence.get("evidence_kind") or (evidence.get("pilot") or {}).get("evidence_kind"),
                           device=(evidence.get("pilot") or {}).get("serial"), sessionId=raw.get("session"),
                           app_version=(evidence.get("pilot") or {}).get("version"), task_id=raw.get("task_id"))
                if raw.get("session_device") == dict(sessionId=obs["sessionId"], serial=obs["device"]):
                    obs["identity"] = dict(task_id=raw.get("task_id"), sessionId=obs["sessionId"], device=obs["device"])
                else:
                    obs["identity"] = {"verified": False}
                if current is row or result.get("first_call") is not None:
                    legacy_sources(obs, current, evidence, raw)
                if obs.get("action_state") not in ("sent", "observed", "outcome-observed"):
                    obs.update(business_status="pending", business_reason="动作送达或执行状态待核")
                step["attempts"].append(obs)
            for supplement in row.get("supplements", []):
                obs = dict(attempt_id=supplement["attempt"], source_gap=f'{ref["attempt"]} / {row["index"]} / {supplement.get("field")}',
                           images=[], evidence_gaps=[], business_status="pending", business_reason="补采现场留待核对",
                           artifacts={"supplement":dict(path=supplement.get("report"))})
                obs["source_attempt"] = ref["attempt"]
                obs.update(observed_at=supplement.get("observed_at"), evidence_kind=supplement.get("evidence_kind"))
                if path := supplement.get("screenshot"):
                    obs["images"].append(dict(original=path, display_path=path, sha256=supplement["sha256"],
                         decision="keep", reason="同状态补采", role="context", moment="recapture"))
                else:
                    obs["evidence_gaps"].append("截图缺失：" + str(supplement.get("reason") or "未完成补采"))
                step["attempts"].append(obs)
