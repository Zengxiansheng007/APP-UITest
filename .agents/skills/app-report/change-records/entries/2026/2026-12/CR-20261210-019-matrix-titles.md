# CR-20261210-019 · 单页证据矩阵与用例标题

| Field | Value |
|---|---|
| Status | validated |
| Target Skill | app-report |
| Change Type | changed |
| Scope | core-skill-md, scripts-and-validation |
| Source | 用户确认八例真机报告版式与标题标点 |
| Baseline | 本次移植基线 bba8019。原开发基线：31e4255，工作区已有单页报告实现；修改前 SKILL.md 的 SHA-256 为 15D583076F0095283414DB2468CAF7E42D045EB63FA203B1EC1514FEE17D9235 |
| Author | Codex |
| Related Records | CR-20261210-018 |

## Summary

模块归档与单文件导出统一使用单页证据矩阵。用例标题允许按语义使用标点。

## Context And Problem

此前记录描述逐例切换。用户在八例报告中确认了顶部目录、各例结论区与证据矩阵，并给出了用逗号分隔条件和结果的标题示例。

## Sections Changed

项目 app-report 的 SKILL.md 增加模块报告版式。tests/test_module_report.py 在公开入口的归档与离线浏览器测试中加入标题断言。

## Decision And Alternatives

目录和正文均读取用例的 title，导航锚点独立生成。原有渲染器已经保留标点，此次将规则和示例纳入技能与回归。

## Detailed Change

全部用例按任务顺序展示。目录支持筛选并直达用例。结论和矩阵的缩略图按比例显示全图，步骤可展开查看各次采集。使用带中文逗号的完整标题检查显示、筛选及跳转。

## Impact Analysis

适用于项目版 app-report 的模块报告，及 app-ui-test 收尾时调用的同一生成入口。

## Validation Evidence

- create-skill 的 `--require-change-records` 校验返回 validated-candidate，各级发现均为 0。
- `test_module_report.py` 4/4 通过，`test_report_entry.py` 3/3 通过。用用户给出的带逗号标题生成归档，复制单文件至空目录后在断网 Chromium 中检查目录文字、正文标题、含逗号的关键词与版本组合筛选及对应锚点。
- 项目技能包、模块渲染器、模板与变更测试的凭据特征扫描无匹配。本次验证使用已有证据与测试数据，无需重新采集真机。

## Safety And Privacy

测试在临时目录使用合成步骤数据。读取报告标题时沿用 HTML 转义，目录筛选使用文本匹配。

## Risks And Follow-up

历史任务按其已保存的标题重建。此次不改写真机取证原件。
