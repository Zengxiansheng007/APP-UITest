---
name: app-explore
description: Use when Codex must explore a released Android P0 case through Appium MCP, locate and operate controls, wait for a business signal or recheck a delivered action. 用于已发布 Android P0 的逐步真机探索、独立取值和模拟回执验证。
---

# Android 逐步探索

真机已有 UiAutomator2 会话时，将创建会话的原始 MCP 回执作为 `session_receipt` 随 `begin` 提交，`sessionId` 使用同一创建结果。按 `next` 取得设备身份和起点页面树。若驱动仅返回 Android ID，入口会通过绑定的 ADB 设备写入 32 字节的一次性随机文件。按返回的指令，从当前 Appium 会话调用 `appium_mobile_file` 读取该文件，原样提交回执。入口核对内容并删除该文件后才允许继续。中途结束时可用 `action=cancel_identity`、本次 attempt 及相同的版本身份字段清理。进入起点后，从会话页面树核对起点文字，并独立读取 APK、前台和截图。若起点有差异，按回执恢复。独立的 `app-prepare` 可在创建会话前使用。

从工作台「项目 Skill」或 `python -m p0 invoke app-explore --request request.json` 进入。只读取当前发布的版本、步骤、测试数据和准备结果。真机探索需已获该设备、APK 和数据范围的执行授权。

1. 真机使用指定的 `mcp__appium_mcp__select_device` 选择已绑定设备，再用 `appium_session_management` 的 create 和选定设备的 capabilitiesHint 建立 Android 会话。核对 serial，将 sessionId 传给入口。模拟使用镜像工具回执，无需设备。在空目录复现样本用 `python -m examples.explore_simulation 空目录`。
2. 提交 `action=begin`、root、evidence_kind、review_id、version、sessionId、context（role、data、start_state）及逐步 plans；模拟另给 observation。每步填写 action（tap/input/observe）、target 和 read 的精确属性、attribute、expected、timeout_s、on_timeout。输入值来自定稿引用的数据。超时、等待条件和预期均须经定稿核对。起点差异返回 app-prepare。
   发布步骤含 binding_ref 时，attribute 必须对应其中的 Android 属性，expected 必须精确等于同版数据引用或常量。若自然语言规则和独立读值的关系尚待确认，回到 app-handoff 补充有来源的 signal，完成新版两次评审后重试。
3. 只执行返回的 next.tool 与 next.arguments 一次。通过同一入口提交 `action=reply`、root、review_id、version、attempt、tool、token、receipt，receipt 使用原始 MCP CallToolResult。读取新的 next，直到步骤结束。检查 result 的 object、read_object、before、evidence、actual、reason。报告可交 app-evidence、app-verify 核对。每次工具回执须对应本会话本调用。
4. 定位歧义或缺信号，重新观察后以相同身份字段及 `action=recheck` 发起复查。已送达只查断言。送达未知时保存现场并恢复起点。业务预期变更回规则与全文评审。会话由创建它的工程师或 Codex 用 session_management delete 收尾。
5. 可选厂商建议使用 `action=propose`，指定该步 attempt、raw 原始界面文字、model、endpoint，确认该原文与厂商后传 confirmed=true。模拟使用 simulation_response 的 chat completions choices。保留样例编号；按建议观察或定位后，仍需 Appium 独立读值。密码和令牌不得写入原文。实际密钥由环境变量 P0_MODEL_KEY 读取。

若建议有助于定位，动作发出前可用 `action=refine` 携带同一次尝试身份和精确 target，重新观察并采用修订定位。新 next 取代旧 token。确认修订仍指向已评审的同一业务对象。

## 模块任务步骤取证

模块任务在 `app-ui-test` 建立任务身份后开始。正式探索的 `begin` 带上 `task_id`，从起点开始按返回的只读观察和业务调用收集回执。提交前保存画面，动作失败或送达未知时读取当前树与截图。每次截图、属性读值、业务回执和发生时刻保存在原尝试。若用 ADB 补查，在对应原件填写来源。

针对编写前目标或按步骤提交的任务材料，在操作前从同一会话调用 `appium_screen_recording` 的 start，保存开始回执。录到时间上限前 stop 取回原片，仍需继续时另起一段。通过 `action=recording` 分别登记这两次回执，可解码区间来自原片时间戳。中断时记录原因，缺少已落盘原片的时段列为缺项。调用 `capture_step` 将同一步的树、独立属性、截图与动作回执归档，返回的相对路径供任务证据索引读取。任务身份包含设备、会话、用例或目标、步骤与尝试，录像帧另填原片 offset_s。

离开当前页前先检查截图。正式任务在原图缺失时查询当前控件树，状态仍一致才再取一张。任务材料的补采用 `recapture_step`，携原步及原设备会话、取图前后控件树和新图回执；恢复后使用新尝试及实际补图时刻。送达未知时仅查现状；恢复需要再次提交或无法核对原页时，填写 `unrecoverable_reason`。补采结果始终回指原缺口。

## Validation

带设备画面的探索在 explorations/<attempt>/start.png 保存起点原件。若最后一次读值已收到而离线核验中断，保留 attempt，提交 action=recheck 继续核验这次回执。

在项目目录运行 `python -m unittest discover -s tests -p test_appium_explore_entry.py`。正向样本应记录一次点击，详情独立读出 SIM-A001；错误详情保留实际值，权限不足或缺信号保留待验证及现场。

## Safety

真机与厂商调用按目标设备、数据与厂商授权范围执行。仅验证模拟流程时使用 simulated 试点与模拟回执。复核定稿发生变化时返回两次评审。
