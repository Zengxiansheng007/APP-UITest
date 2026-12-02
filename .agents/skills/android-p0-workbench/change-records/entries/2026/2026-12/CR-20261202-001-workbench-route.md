# CR-20261202-001 - Android 工作台兼容入口

| Field | Value |
|---|---|
| Status | applied |
| Target Skill | android-p0-workbench |
| Change Type | changed |
| Scope | core-skill-md, downstream-and-handoff |
| Source | 用户确认 v1.1 隔离规格 |
| Baseline | 2cf48fa |
| Author | Codex |

## Summary

保留工作台旧名并指向 app-uitest。

## Context And Problem

旧版说明将间隔截图作为手机入口，新版要求原生 MP4 与触点。

## Sections Changed

工作台 SKILL.md 的触发、材料及路由。

## Decision And Alternatives

保留原包名和旧试点查看入口。

## Detailed Change

调用 app-uitest，沿用当前试点目录，按用户任务选取子入口。

## Impact Analysis

旧链接继续有效，新增工作流由本端发布清单维护。

## Validation Evidence

在仓库运行 python -m unittest discover -s tests -p test_public_workbench.py，检查 9 个 APP 子入口与未知入口返回。

## Safety And Privacy

历史原件仍在试点目录。此变更仅记录路由及公开命令，未写入账号或生产数据。

## Risks And Follow-up

真机与业务人员验收延期。
