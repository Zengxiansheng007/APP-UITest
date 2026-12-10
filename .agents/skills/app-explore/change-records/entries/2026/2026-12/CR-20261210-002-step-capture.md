# CR-20261210-002 · 任务步骤取证与单轮补图

| Field | Value |
|---|---|
| Status | validated |
| Target Skill | app-explore |
| Change Type | changed |
| Scope | core-skill-md, downstream-and-handoff |
| Source | 本地工单 T02、T04 |
| Baseline | 本次移植基线 bba8019。原开发基线：cc102d9，SKILL.md SHA-256 0A942397330AA8FD3914D3EF0D2D56279B4A508C96BCEDDECD27C5DB3A752016 |
| Author | Codex |

## Summary

每个步骤尝试可以定位到当次 Appium 回执、读值、原图及原片区间。相同缺口的补图记录可重开。

## Context And Problem

原尝试能保存截图和 XML，遇到截图失败、未知送达、录像中断时，缺少对应的操作时点与原片覆盖说明。补图入口允许为同一缺口反复新建尝试。

## Sections Changed

SKILL.md 的模块任务步骤取证章节补充任务录屏、时间戳、原件来源和单轮只读补采。

## Decision And Alternatives

保留现有正式探索的逐调用状态机，增加可由编写前任务使用的回执归档入口。原片实际覆盖区间使用逐帧解码的 PTS。

## Detailed Change

任务观察按设备、会话、用例、步骤、尝试归档。碰到送达未知时记录仍可取得的当前状态。同状态补采前后核对页面树，补采结果回指原缺口。

## Impact Analysis

任务编排可以持久保存尝试。证据清洗与离线报告按任务内的相对路径查回来源。原有正式探索的开始及回复动作保留原接口。

## Validation Evidence

原开发分支的受控步骤取证与正式探索入口检查使用 FFmpeg 及 Appium 模拟回执。受控实验核对读值、图片、动作回执次数、重复补图请求和中断录像的可用时段。实际解码样例 MP4 的 115 帧并从 0.52 秒处提取 PNG。create-skill 结构检查 P0/P1/P2 均为 0。真机集成按本批实际任务另行登记。

## Safety And Privacy

新接口在本机归档本次原件。补图只读取画面与树，不派发提交；授权数据由发起任务的人核对。改动文件未嵌入业务账号、密钥或会话内容。

## Risks And Follow-up

需在授权设备上核对真实 Appium 工具的停止回执与本地媒体解码。缺原片或解码器时记录具体缺口。
