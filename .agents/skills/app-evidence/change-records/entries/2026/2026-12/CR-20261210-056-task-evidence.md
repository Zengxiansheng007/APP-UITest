# CR-20261210-056 · 模块任务证据索引

| Field | Value |
|---|---|
| Status | validated |
| Target Skill | app-evidence |
| Change Type | changed |
| Scope | core-skill-md, downstream-and-handoff |
| Source | Android MCP 探索取证与 HTML 报告 T05、T06 |
| Baseline | 本次移植基线 bba8019。原开发基线：cc102d9ee2a5dacf10e2cbdb0222423581706726 |
| Author | Codex |

## Summary

一次模块任务的全部候选图、原件和尝试可从离线入口回查。

## Context And Problem

既有入口按单个正式尝试查询，缺少跨用例的图片清洗决定和逐次的控件断言。

## Sections Changed

更新 SKILL.md 的任务入口、返回字段、验证方式及报告交接。p0/task_evidence.py 实现清洗和判定，evidence_entry 按任务编号分派。

## Decision And Alternatives

使用文件 SHA-256 判断完全相同的图像内容，对近似画面保留独立资源。使用既有 Android 控件定位器复核现场。

## Detailed Change

保留候选图每次出现的位置、判定及理由。依次区分原步骤、重试和补采。分别登记业务状态、缺图等证据缺项。

公开 `classify_image` 按步骤、尝试、出现序号和摘要保存用途、相关性与理由。同一索引整理正式探索和直接采集的重复图、原步补采回链和可信原片区间。控件结论复核建任务时登记的预期及动作回执。

## Impact Analysis

模块报告消费同一索引。历史 P0 尝试沿原有入口查询。

## Validation Evidence

test_task_evidence.py 覆盖受控 C04 至 C06、越界路径和摘要失效。test_evidence_entry.py 验证既有入口五种行为。测试数据使用专设包名及生成的小图。

## Safety And Privacy

离线索引核验任务相对路径和摘要。原件可能包含设备现场信息，按任务约定的读者范围分享。

## Risks And Follow-up

原片存在时仍需人工判读覆盖的转场区间。实际八例集成的设备结果另行记录。
