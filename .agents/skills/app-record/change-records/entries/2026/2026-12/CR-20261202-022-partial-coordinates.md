# CR-20261202-022 · 单轴触点与独立测点

| Field | Value |
|---|---|
| Status | validated |
| Target Skill | app-record |
| Change Type | changed |
| Scope | core-skill-md, downstream-and-handoff |
| Source | 录制 2559460726354c37b15d400d9b71d044 的公开入口回执 |
| Baseline | e280159fee0a54cbdb0a3a58aff2f81bd9802ea9，SKILL.md SHA-256 BFD791CEB3481204FA1734840F8EA8AC094944EAE97F36AFC41F80547C2E2C57 |
| Author | Codex |
| Related Records | CR-20261202-019 |

## Summary

补充缺轴单指事件的取证、抽查与候选交接说明。

## Context And Problem

真机末次触点 T0017 位于槽 9，首次接触只报告 Y。原有指引没有说明这种接触如何核对落点。

## Sections Changed

SKILL.md 的 Validation 新增部分坐标的处理办法。同步更新核心操作与交接分类索引。

## Decision And Alternatives

以当前槽在接触时可证实的轴值为准。借用另一槽的 X 或用稍后完整坐标倒推出起点都会引入无来源的落点。

## Detailed Change

原始单轴及设备时刻保存在 `partial_points`。缺轴的单指手势交接为 `unknown`、`needs_review`。选中该点作独立抽查会产生失败项，整次抽查不能通过；其他点仍可分别核对。

## Impact Analysis

转写者可按编号和时段定位需人工辨认的操作。报告须区分所抽测点的结论和未抽测事件的状态。

## Validation Evidence

隔离安装的公开入口对该真机手录保留 11 个通过的指定测点。T0017 单独列为待核，视频时段为 55784–55789 ms，设备读数为 raw_x=null、raw_y=2248。可在项目 `runs/qwen-live-20261202012453/recordings/2559460726354c37b15d400d9b71d044/verification/gesture-review/installed-check.json` 复核。

模拟反例见 `tests/test_gestures.py` 的 `test_first_use_of_slot_with_only_y_keeps_earlier_gestures`，另将缺轴事件明确列作测点，检查该项失败、整体 verified 为假。包级检查使用 create-skill 的 `validate_create_skill.py .agents/skills/app-record --require-change-records`，结果为 validated-candidate。对包内密钥格式和凭据赋值的文本扫描未命中。

## Safety And Privacy

变更记录只摘取触点编号、坐标与时间；真机文件由原工作区保管。

## Risks And Follow-up

T0017 的 X 与具体操作仍待核实。其他设备可用相同入口按各自的独立观察重新判定。
