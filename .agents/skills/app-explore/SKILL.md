---
name: app-explore
description: Use when Codex must explore a released Android P0 case through Appium MCP, locate and operate controls, wait for a business signal or recheck a delivered action. 用于已发布 Android P0 的逐步真机探索、独立取值和模拟回执验证。
---

# Android 逐步探索

从工作台「项目 Skill」或 `python -m p0 invoke app-explore --request request.json` 进入。只读取当前发布的版本、步骤、测试数据和准备结果。真机探索需已获该设备、APK 和数据范围的执行授权。

1. 真机使用指定的 `mcp__appium_mcp__select_device` 选择已绑定设备，再用 `appium_session_management` 的 create 和选定设备的 capabilitiesHint 建立 Android 会话。核对 serial，将 sessionId 传给入口。模拟使用镜像工具回执，无需设备。在空目录复现样本用 `python -m examples.explore_simulation 空目录`。
2. 提交 `action=begin`、root、evidence_kind、review_id、version、sessionId、context（role、data、start_state）及逐步 plans；模拟另给 observation。每步填写 action（tap/input/observe）、target 和 read 的精确属性、attribute、expected、timeout_s、on_timeout。输入值来自定稿引用的数据。超时、等待条件和预期均须经定稿核对。起点差异返回 app-prepare。
   发布步骤含 binding_ref 时，attribute 必须对应其中的 Android 属性，expected 必须精确等于同版数据引用或常量。若自然语言规则和独立读值的关系尚待确认，回到 app-handoff 补充有来源的 signal，完成新版两次评审后重试。
3. 只执行返回的 next.tool 与 next.arguments 一次。通过同一入口提交 `action=reply`、root、review_id、version、attempt、tool、token、receipt，receipt 使用原始 MCP CallToolResult。读取新的 next，直到步骤结束。检查 result 的 object、read_object、before、evidence、actual、reason。报告可交 app-evidence、app-verify 核对。每次工具回执须对应本会话本调用。
4. 定位歧义或缺信号，重新观察后以相同身份字段及 `action=recheck` 发起复查。已送达只查断言。送达未知时保存现场并恢复起点。业务预期变更回规则与全文评审。会话由创建它的工程师或 Codex 用 session_management delete 收尾。
5. 可选厂商建议使用 `action=propose`，指定该步 attempt、raw 原始界面文字、model、endpoint，确认该原文与厂商后传 confirmed=true。模拟使用 simulation_response 的 chat completions choices。保留样例编号；按建议观察或定位后，仍需 Appium 独立读值。密码和令牌不得写入原文。实际密钥由环境变量 P0_MODEL_KEY 读取。

若建议有助于定位，动作发出前可用 `action=refine` 携带同一次尝试身份和精确 target，重新观察并采用修订定位。新 next 取代旧 token。确认修订仍指向已评审的同一业务对象。

## Validation

带设备画面的探索在 explorations/<attempt>/start.png 保存起点原件。若最后一次读值已收到而离线核验中断，保留 attempt，提交 action=recheck 继续核验这次回执。

在项目目录运行 `python -m unittest discover -s tests -p test_appium_explore_entry.py`。正向样本应记录一次点击，详情独立读出 SIM-A001；错误详情保留实际值，权限不足或缺信号保留待验证及现场。

## Safety

真机与厂商调用按目标设备、数据与厂商授权范围执行。仅验证模拟流程时使用 simulated 试点与模拟回执。复核定稿发生变化时返回两次评审。
