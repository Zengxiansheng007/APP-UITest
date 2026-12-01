"""Project a reviewed Android case into the branch-owned UI-Test v2 formats."""
from .review import questions
from .review_format import human_view


def project(case, review_id, version, branch_id):
    issues = questions(case)
    if issues:
        raise ValueError("\n".join(issues))
    if (not all(isinstance(x, str) and x.strip() for x in (review_id, branch_id))
            or type(version) is not int or version < 1):
        raise ValueError("请提供有效用例、分支和发布版本")
    identity = dict(case_id=review_id, branch_id=branch_id)
    values = dict(case["data"])
    parameters = {}
    bindings = []
    for index, label in enumerate(sorted(values), 1):
        parameter_id = f"P{index}"
        pointer_key = label.replace("~", "~0").replace("/", "~1")
        bindings.append(dict(parameter_id=parameter_id, label=label,
                             ref=f"test-data:/parameters/{pointer_key}"))
        parameters[label] = parameter_id
    defaults = {}
    steps = []
    for index, step in enumerate(case["steps"], 1):
        step_id = f"S{index}"
        defaults[step_id] = step["expected"]
        evidence = list(dict.fromkeys([step["source"]] +
                                      [item["source"] for item in step.get("expected_sources", [])]))
        signal = step.get("signal")
        binding = {}
        if signal:
            binding = dict(binding_ref="android-attribute:" + signal["attribute"])
            evidence = list(dict.fromkeys([*evidence, signal["source"]]))
            operator = "equals"
            if "data_ref" in signal:
                expected_ref = "parameter:" + parameters[signal["data_ref"]]
            else:
                defaults[step_id] = signal["value"]
                expected_ref = f"test-data:/expected_defaults/{step_id}"
        else:
            # Preserve historical v2 projections so their published checksums still resolve.
            matches = {label for label in step["data_refs"] if step["expected"] in
                       (values[label], "输入框文字精确等于" + label, "详情显示 " + values[label])}
            if len(matches) == 1:
                operator, expected_ref = "equals", "parameter:" + parameters[matches.pop()]
            else:
                operator, expected_ref = "visible", f"state:{step_id}"
        assertion = dict(assertion_id=f"A{index}", operator=operator, expected_ref=expected_ref,
                         evidence=evidence)
        steps.append(dict(step_id=step_id, section="feature", intent=step["action"],
                          action=step["action"], module_id="android", expected_result=step["expected"],
                          parameter_ids=list(dict.fromkeys(parameters[k] for k in step["data_refs"])),
                          evidence=evidence, postconditions=[assertion], **binding))
    if not bindings:
        # Both v2 schemas require one parameter. An existing reviewed expectation is valid test data.
        values["预期结果"] = case["steps"][0]["expected"]
        bindings.append(dict(parameter_id="P1", label="预期结果", ref="test-data:/parameters/预期结果"))
    source = dict(schema_version="ui-test.source-case.v2", **identity, case_version=version,
                  title=case["title"], display_name=case["title"], priority="P0", risk_level="R2",
                  scope={k: case[k] for k in ("role", "preconditions", "source")},
                  parameter_bindings=bindings, steps=steps, dependency_refs=[])
    data = dict(schema_version="ui-test.test-data.v2", **identity, data_revision=version,
                parameters=values, generation_rules={}, runtime_refs=[], expected_defaults=defaults,
                metadata=dict(owner=case["role"], manually_editable=True))
    return source, data, human_view(case)
