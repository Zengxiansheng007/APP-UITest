# Android MCP 任务报告

在项目目录运行 `python -m p0 invoke app-ui-test --request 请求.json`。每次请求用 `{"entry":"app-explore","input":{...}}` 包裹。首次 input 示例：

```json
{
  "action": "start_task",
  "mode": "goal",
  "root": "D:/项目/探索原件",
  "product_dir": "D:/项目/APP",
  "module": "站点",
  "device": "本次选定设备",
  "evidence_kind": "live",
  "environment": {"package": "实际测试包"},
  "cases": [{"case_id":"city","title":"查看城市入口","steps":[{"step":"1","action":"独立读取频道标题"}]}]
}
```

后续 input 均带相同的 `root` 与返回的 `task_id`。先核对设备、应用、角色、数据和获准范围。使用 `bind_session` 和同一设备新建会话的 `sessionId`、`session_receipt` 及 `package` 绑定任务。模拟材料标记 `evidence_kind=simulated`。若原真机会话已结束，已收取各段录屏，可用 `resume_session` 附上 `previous_sessionId` 与同一设备的新会话回执继续 reviewed/goal 任务。既有观察保留原会话身份。

- `published` 从本试点的有效发布读取用例。创建任务后按 app-explore 的 `begin` 和 `reply` 协议执行，每次请求附任务编号。最后一个成功或失败回执会返回模块报告。
- `reviewed` 可在一个任务内输入多条人工确认用例。`source` 指向原稿，每例给出 `case_id`、`version`、`title`、`preconditions` 及原文 `steps`。特殊前置使用独立步骤号。复合业务预期保留全文。可由唯一属性核验的步骤可填 `assertion_kind=control`，依赖连续画面的步骤填 `transition`。
- `goal` 以目标和步骤识别编写前的探索。没有业务预期时省略 `expected`，收尾时核对观察事实。

1. 在现场调用 Appium MCP 的录屏 start，并将原回执送入 `action=recording`，附独立 `segment_id` 和 `event={action,receipt,observed_at}`。观察时刻均带时区。达到录屏时限时先取回上一段，再开新段。
2. reviewed 和 goal 在离开当前页面前调用 `capture_step`。提供 `case_id,step,attempt_id,event`。每个尝试编号对应一个时点。event 内附 `tree,screenshot,action_receipt,read_receipt` 的原始 MCP 回执，`read` 记录调用使用的 selector、attribute、elementUUID 和已有预期。用 `moment` 区分起点、提交前、结果、失败或超时，用 `action_state=uncertain` 保留送达未知的状态。补查来源按材料填写 `sources`，具体缺项写入 `gaps`。
3. 结果图缺失时，用 `recapture_step` 指定 `case_id,step,original_attempt`，提交同设备、同会话的取图前后树与截图两个时点的现场回执（`tree,screenshot,confirm_tree`）。无法安全复原时写 `unrecoverable_reason`。保留首次缺口以及本轮补图记录。
4. 离场前以原 `segment_id` 送回录屏 stop 回执，核对原片及实际覆盖区间。用 `finish_task` 收尾；中途停止用 `interrupt_task` 并填写具体 `reason`。独立重测从新任务开始。
5. 收尾返回 `html`。交付失败时读取 `delivery.reason`，修复归档条件后向 `app-report` 提交同一 `root,task_id` 重建。通过 `app-evidence` 输入 `root,task_id,case_id,step` 查回原件；单文件导出见 app-report。

复合预期由审阅者查看原件后，可在收尾前调用 `assess_case`，提交 `case_id`、`assessment.status`（passed、failed、pending）、`reason` 及 `evidence`。证据数组逐项填写本例的 `step` 和 `attempt_id`。涉及首屏或弹框顺序时，在依据中写明实际复看的录像段和原片时刻。报告保留各次机器读值与结论，并单列整例复核。若返回 closing，按返回段号取回录像并回送 stop；设备断连时可提交含原因的 interrupt_task 交付已有素材。
