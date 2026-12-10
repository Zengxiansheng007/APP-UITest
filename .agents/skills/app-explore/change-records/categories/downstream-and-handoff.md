# downstream-and-handoff Change Ledger

## Purpose

记录 Appium 真机探索的会话与起点要求。

## Outline

| Date | Change ID | Section | Change Type | Summary | Status |
|---|---|---|---|---|---|
| 2026-12-10 | CR-20261210-002 | downstream-and-handoff | changed | 任务步骤取证与单轮补图 | applied |
| 2026-12-02 | CR-20261202-021 | Android 逐步探索 | fixed | 复用已绑定会话获取起点页面树 | validated |

## Detailed Records

### CR-20261210-002 · 任务步骤取证与单轮补图

[变更和验证记录](../entries/2026/2026-12/CR-20261210-002-step-capture.md)

### CR-20261202-021 · 真机会话起点

旧入口在 UiAutomator2 占用系统服务后再次请求页面树。现从当前会话读取，并核对设备、应用和授权上下文。[变更详情](../entries/2026/2026-12/CR-20261202-021-live-session-start.md)
