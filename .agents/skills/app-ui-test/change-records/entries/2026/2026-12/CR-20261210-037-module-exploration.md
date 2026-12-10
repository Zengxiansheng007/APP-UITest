# CR-20261210-037 · MCP 任务取证与模块报告

| Field | Value |
|---|---|
| Target Skill | app-ui-test |
| Status | validated |
| Source | Android MCP 探索取证与 HTML 报告 T03、T07 |
| Baseline | 本次移植基线 bba8019。原开发基线：cc102d9，SKILL.md SHA-256 0B598ACA58EC97A7182CAB8FB4CEBE17932A547E9EA11F2D33EBBF0BD888B1B2 |

## Summary

从工作台启动已发布用例、人工确认用例集或编写前探索。任务收尾返回主测模块报告。

## Context And Problem

原入口为每次尝试保存 JSON。一个模块内有多个用例时，读者需要查看各用例的现场及中断位置。

## Sections Changed

总入口 SKILL.md 增加任务入口。references/module-exploration.md 记录请求字段和收尾方法。

## Decision And Alternatives

沿用既有发布版的 begin/reply 协议。编写前和人工确认用例集保存现场原件并保留各自来源。

## Detailed Change

任务清单逐步落盘，收尾记录独立于 HTML 写入。输出条件恢复后可以从同一次材料重建。

## Impact Analysis

app-explore 保存步骤和录屏，app-evidence 复核并索引，app-report 负责归档、交互查看及导出。

## Validation Evidence

项目 tests/test_exploration_task.py 覆盖已发布版本的最后回执、编写前目标实际读值、中断、输出被占用及离线重建。真机结果归入当次任务报告。

## Safety And Privacy

文档样例使用占位的设备和应用；现场复查按任务身份关联。送达未知时仅取当前现场。

## Risks And Follow-up

业务效果须逐条核对当次真机证据。缺少对应区间的转场断言保持待验证。
