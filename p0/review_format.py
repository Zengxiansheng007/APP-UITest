"""Chinese review templates and text shared by GUI and offline skill entry."""
FIELDS = dict(title="用例标题", role="角色", preconditions="前置条件", data="测试数据",
              source="材料来源", steps="业务步骤")
STEP_FIELDS = dict(action="业务操作", expected="预期结果", source="步骤来源", data_refs="引用数据",
                   expected_sources="预期依据")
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


def human_view(case):
    """Four business columns shared by full review and the released branch."""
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
        lines.extend(("", human_view(case)))
    for index, step in enumerate(case["steps"], 1):
        if full:
            lines.append(f"步骤 {index} 来源　{step['source']}")
            for claim in step.get("expected_sources", []):
                lines.append(f"预期依据　{claim['source']}　{claim['expected']}")
        else:
            lines.extend(("", f"步骤 {index}　{step['action']}", f"成功条件　{step['expected']}"))
            for ref in step["data_refs"]:
                lines.append(f"引用数据　{ref} = {case['data'][ref]}")
    return "\n".join(lines)
