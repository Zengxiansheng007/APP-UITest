# CR-20261210-018 · 模块归档与单文件导出

| Field | Value |
|---|---|
| Status | validated |
| Target Skill | app-report |
| Change Type | changed |
| Scope | core-skill-md, scripts-and-validation, downstream-and-handoff |
| Source | T01、T08；C05、C07、C08、C09 |
| Baseline | 本次移植基线 bba8019。原开发基线：cc102d9ee2a5dacf10e2cbdb0222423581706726 |
| Author | Codex |

## Summary

按产品和主测模块归档一次任务的多个用例，按需导出自包含 HTML。

## Context And Problem

此前从单次尝试离线重建，静态报告需依赖原始截图路径；多个步骤与重试缺少联动选择。

## Sections Changed

项目 app-report 增加任务归档和按需导出的请求说明。报告入口、回放入口、历史读数选择、模块视图和对应测试同步调整。

## Decision And Alternatives

同一任务使用稳定归档身份。归档保存展示图片，源记录保留原路径，每次出现的图片有独立步骤归属。

## Detailed Change

浏览器使用本地脚本联动三个选择框与大图。显式导出时仅内嵌该归档引用且摘要可信的代表图。

同一任务运行中的预览与最终归档共用带来源校验的路径，串行构建后原子发布。报告标明模拟证据、原片 PTS、墙钟覆盖及补图回链。

## Impact Analysis

项目 app-ui-test 收尾和 app-report 手动重建共用相同任务索引。历史单尝试报告保持同步入口，提供归属的回放进入模块归档。

## Validation Evidence

`python -B -m unittest discover -s tests -p test_module_report.py -v` 覆盖同任务两例、重测、重建、历史重试、预期与实际值、缺图及单文件浏览器行为。`test_report_entry.py` 保留历史兼容检查。模块报告 3/3 通过，含本机无头 Chrome 的断网、大图、缺图和选择切换；历史入口 3/3 通过。公开回放测试 test_published_replay.py 3/3 通过，其中一次用产品及模块参数生成实际归档。create-skill --require-change-records 检查为 validated-candidate，P0、P1、P2 均为 0。Skill、报告模块与新增测试的密钥特征扫描无命中。沙箱内浏览器启动未返回；浏览器行为使用获准的本机 Chromium 复验。

## Safety And Privacy

归档使用原图摘要校验，界面文本经过 HTML 转义。测试以受控数据运行。

## Risks And Follow-up

独立文件用于浏览步骤、截图与缺项；深查原始 XML、回执或视频需保存对应尝试目录。
