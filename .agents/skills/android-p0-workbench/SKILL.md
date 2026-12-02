---
name: android-p0-workbench
description: 以旧版 Android P0 工作台名称打开既有试点或进入新版 app-ui-test。Use when reopening an Android workbench pilot by its original skill name.
---

# Android P0 工作台兼容入口

调用本项目的 [APP-UI-TEST](../app-ui-test/SKILL.md)，传入用户给定的试点目录和任务。从包含 p0 的目录运行 `python -m p0 --root <试点目录>` 可重开历史评审、两类录制及报告。查询某一步时转交 app-evidence。

## Validation

通过 `python -m p0 list` 核对实际安装版本及入口。历史画面录制可从工作台“打开历史画面录制”查看。需要本版手机候选时提供同次 MP4 与触点文件。

## Safety

打开旧试点时保留原件和实际完成状态。执行新的真机操作前按当前试点和授权重新核对起点。
