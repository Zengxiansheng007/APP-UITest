"""Chinese review templates and text shared by GUI and offline skill entry."""
FIELDS = dict(title="用例标题", role="角色", preconditions="前置条件", data="测试数据",
              source="材料来源", steps="业务步骤")
STEP_FIELDS = dict(action="业务操作", expected="预期结果", source="步骤来源", data_refs="引用数据",
                   expected_sources="预期依据", signal="读值绑定")
STATES = dict(draft="待确认规则", rules_confirmed="待评审全文", final="已定稿")
TEMPLATE = dict(title="", role="", preconditions="", data={}, source="手写材料",
                steps=[dict(action="", expected="", source="手写材料第 1 步", data_refs=[])])


def translate(case, to_chinese):
    fields, steps = FIELDS, STEP_FIELDS
    if not to_chinese:
        fields = {value: key for key, value in fields.items()}
        steps = {value: key for key, value in steps.items()}
    if not isinstance(case, dict):
        raise ValueError("请按中文模板填写用例对象")
    result = {fields.get(k, k): v for k, v in case.items()}
    name = "业务步骤" if to_chinese else "steps"
    if not isinstance(result.get(name), list) or not all(isinstance(s, dict) for s in result[name]):
        raise ValueError("业务步骤应是模板中的步骤列表")
    result[name] = [{steps.get(k, k): v for k, v in step.items()} for step in result[name]]
    return result


def review_human_view(case):
    """Render the review with the installed authoring version, preserving the release reader."""
    from pathlib import Path
    from .install import read
    from .public import PACKAGE

    release = read(PACKAGE / "release.json")
    if release.get("installation_lock"):
        import hashlib
        import json
        import runpy
        from .install import resolve_entry

        upstream = resolve_entry(PACKAGE.parent, "test-case-authoring", release)
        renderer = Path(upstream["test-case-authoring"]["path"]) / "scripts/formal_human_view.py"
        fingerprint = hashlib.sha256(json.dumps(case, sort_keys=True).encode()).hexdigest()
        request = dict(schema_version="ui-test.tca-human-view-request.v1", display_name=case["title"],
                       identity=dict(renderer_version="tca-human-view-v1", build_fingerprint=fingerprint),
                       request_hash=fingerprint, steps=[
                           dict(sequence=i, operation=s["action"], expected=s["expected"], assertions=[],
                                parameters=[dict(label=k, value=case["data"][k]) for k in s["data_refs"]])
                           for i, s in enumerate(case["steps"], 1)])
        return runpy.run_path(str(renderer))["render_formal_human_view"](request)["markdown"].rstrip()
    return human_view(case)


def human_view(case):
    """Stable four-column format of existing APP release artifacts."""
    def cell(value):
        return str(value).replace("\\", "\\\\").replace("|", "\\|").replace("\n", "<br>")

    rows = ["| 序号 | 操作 | 参数/数据 | 预期结果 |", "|---|---|---|---|"]
    for index, step in enumerate(case["steps"], 1):
        data = "，".join(f"{ref} = {case['data'][ref]}" for ref in step["data_refs"])
        rows.append("| " + " | ".join(map(cell, (index, step["action"], data, step["expected"]))) + " |")
    return "\n".join(rows)


def render_review(case, full):
    lines = [case["title"]]
    if full:
        lines.extend((f"角色　{case['role']}", f"前置条件　{case['preconditions']}",
                      f"材料来源　{case['source']}", "测试数据"))
        lines.extend(f"  {k} = {v}" for k, v in case["data"].items())
        lines.extend(("", review_human_view(case)))
    for index, step in enumerate(case["steps"], 1):
        if full:
            lines.append(f"步骤 {index} 来源　{step['source']}")
            for claim in step.get("expected_sources", []):
                lines.append(f"预期依据　{claim['source']}　{claim['expected']}")
        else:
            lines.extend(("", f"步骤 {index}　{step['action']}", f"成功条件　{step['expected']}"))
            for ref in step["data_refs"]:
                lines.append(f"引用数据　{ref} = {case['data'][ref]}")
        if "signal" in step:
            signal = step["signal"]
            expected = (f"数据「{signal['data_ref']}」 = {case['data'][signal['data_ref']]}"
                        if "data_ref" in signal else repr(signal["value"]))
            lines.append(f"读值绑定　{signal['attribute']} 精确等于 {expected}　依据　{signal['source']}")
    return "\n".join(lines)
