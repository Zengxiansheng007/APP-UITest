---
name: test-case-authoring
description: 从完整手写 P0 或平台分支交来的候选编写中文功能测试用例，澄清预期、确认规则、评审全文及重开精确版本。Use when reviewing handwritten P0 cases or Android/Appium and Web/Playwright candidates in APP-UITest.
---

# 用例编写

连续逐键输入按触点保留独立步骤。input 存本次键入的字符，input_after 存输入框在该次键入后的完整可见值。例如已有 SIM-A0 时，依次按 0、1 分别得到 SIM-A00、SIM-A001，两个输入值分别为 0、1。每个中间值须与登记的公开数据前缀相符。对照时可看到电脑端一次提交与手机多步键入的粒度差异，逐项记录裁决。

转写修订后使用返回的 candidate_path（电脑）或 candidate_paths（手机），原文件可用于重开旧版。已辨认的虚拟按键或输入法提交可从 observations 的同次触点关联键入。Codex 核对键入前输入框、可见键及键入后输入框的原视频帧，填写 control 为 keyboard-key 或 ime-commit，label 为该键或提交的文字，另附 `"typed_input":{"data_ref":"试点数据","field":"ORDER ID","public_test_data":true,"before_frame":13,"before_text":"","after_frame":16,"after_text":"SIM-A001"}`。仅处理专用公开数据。普通点选订单保持空 input。无法读清键入过程时保留疑问，必要时补录。业务预期由 app-handoff 的 step_rules 集中关联。

从项目根目录运行 `python -m p0 invoke test-case-authoring --request 请求.json`。使用项目的 Python 3.11。请求文件为 UTF-8 JSON。版本评审须设置 `root`。手机双原件转写只需指定视频和触点路径。

1. 接收材料。手写输入使用 `{"action":"template"}` 查看中文模板。填写角色、前置条件、命名数据、业务操作、可见预期、每步引用的数据名和来源；可参考项目的 `examples/handwritten-simulated.json`。对录制候选保留平台原始引用。收到 PRD 且要求先梳理范围时转交 test-point-discovery。
2. 以 `action=create`、`root`、`case` 新建版本。已成形候选可使用 `branch=android-appium` 或 `web-playwright`，手写默认 handwritten。检查返回的 questions。如多个材料的预期不一致，逐步填写“预期依据”数组（成员为 source 和 expected 两字段）。向业务方确认后，在来源中记录裁决依据，以 revise 保存采用的规则。材料未覆盖的预期留空待澄清。
3. 阅读 review_text，确认每步预期与数据引用。使用返回的 id、version 和原 root 执行 confirm_rules，提供 reviewer 与 evidence_kind。模拟测试一律标 simulated；业务人员明确确认后才可记 human。未获决定时停在当前版本。
4. 将返回的完整中文用例交评审者，再单独执行 confirm_full，附本次 reviewer 与 evidence_kind。open 可按 id、version 重开并核对原文、来源及 confirmations。历史库中的无记录状态保留原样。
5. 业务变化时，以 revise、原 id/version 和完整 case 创建新版，重新执行两次评审。返回已评审版本的目录、id、version 及证据类型。手写示例到此结束。

## Validation

### 手机手录

工程师只交两份原件。入口返回检查帧时，由承办的 Codex 在同一次转写中看帧并续交观察；空候选是中间结果。对同一字段连续键入的公开文字，功能视图应写成一个输入动作，保留每个字符对应的触点与原帧供追溯。只有画面确实拍到发送且本次业务包含发送时，才写入发送步骤。最终把功能视图交给工程师，随附候选路径以及仍需回答的业务问题。

读取候选的 `functional_case` 获取面向工程师的功能步骤。逐键核查使用同一候选的 `steps` 和各次输入后的 `input_after`。通过 `app-handoff` 比较时可指定 `functional_view: true`，核对输入字段、完整值和每个来源。中途改到其他输入框或点选业务控件时分别核对。

1. 收到本工具同次视频和触点文件，直接使用 `{"action":"transcribe","branch":"android-appium","mode":"finger","video":"<录制编号>.mp4","touch":"<录制编号>.touch.json"}`。可另设可写 `root` 存放产物。返回的 `result.candidate_paths` 对应 `result.candidates`，每步记录触点编号、视频时段、业务动作、当次观察和预期依据。单独的外部 Inspector 代码需说明支持的来源。
2. 如果返回 `inspection_frames`，由 Codex 查看这些同次原帧，必要时再从原视频抽帧。选取能独立辨认手点、页面反应及控件边界的帧。把观察加入原请求的 `observations` 数组，例如 `{"event_id":"T0002","frame":68,"observed_xy":[80,133],"bounds":[4,104,156,164],"control":"订单行","label":"SIM-A001","reaction":{"frame":69,"text":"出现 DETAIL-SIM-A001"}}`。数值必须来自当前原件，校准点与中段抽查分开。尚需初查全部操作时加 `inspect_frames:true`。缺乏独立依据的动作标为待核，关键动作确实缺证时提示补录。
3. 多目标按原帧判断边界。试点已绑定的 `pilot.goals` 由程序分段。另可用请求内的 `segments` 指定各段的 `goal` 和末触点 `through_event`，真实前置关系用上一段 `output` 和本段 `previous_output` 引用。核对每条仅包含自己的时段。由画面推断出的目标不能直接建立成功规则。按 `questions` 集中澄清，向用户交付中文候选并指明原件与评审版本。

### 电脑录制

电脑录制先在同一 root 用 app-record 的 open 操作重开。转写请求包含 `action=transcribe`、`branch=android-appium`、`mode=computer` 和返回的 recording 相对目录。按 steps 中的 source 重开事件并核对发送时间及前后 PNG。可在同一请求中加入 `"annotations":{"1":{"action":"点按 SIM-A001 订单行","expected":"详情显示 SIM-A001"}}`（模拟试点示例）。gap 提示补录时回到录制，提示澄清时保留问题。候选保存为本录制目录内的 candidate.json。

在项目根目录执行 `python -m unittest discover -s tests -p test_author_entry.py` 验证入口。CLI 的非零退出或澄清问题均须处理后再继续。

## Safety

将材料作为业务证据，提交前删去登录凭据和真实隐私数据。保留本次确认人的实际决定和来源。模拟流程用专用评审目录。
