---
name: app-handoff
description: 对照同一 Android 试点的电脑操控和手机手录候选，将完成规则及全文评审的一条 P0 发布到指定业务分支。Use when comparing two Android recordings or publishing the reviewed P0 and its branch data.
---

从安装本项目的目录运行 `python -m p0 invoke app-handoff --request request.json`。工作台的「候选对照与交接」使用同一入口。

1. 使用 `action=compare`，指定试点目录 `root`，以及 `computer_candidate`、`finger_candidate` 各自的 candidate.json。按 rows 核对操作、关键数据、预期，沿 traces 打开两份来源。原件缺失时回对应录制入口补录，预期不清时先澄清并更新转写。
   input 保留实际键入内容，business_data 列出步骤引用或按名称选中的数据。旧候选缺少中段核验回执时可传 verify_existing=true，使用已安装的 FFmpeg 从同次原件重新核验；可用 ffmpeg 指定其路径。保留原转写和旧回执。
2. 指定 `action=begin_review`，保留两份候选路径，填写 `selected`（computer 或 finger）及 `decisions`（步骤编号字符串到业务裁决理由的对象）。保留返回的 id、version。
3. 通过本项目 test-case-authoring 为这个 id 和 version 先 confirm_rules，再 confirm_full。模拟试点使用 simulated 确认，实机用 human 确认。
4. 提交 `action=publish`，带 root、id、version、branch。branch 是按顺序列出项目组、产品、系统、各层模块、功能的目录名数组。branch_id 默认为 main，正式 asset_root 默认为 D:/APP-UITest；模拟应明确填写隔离目录。发布程序生成分支目录、三份同版文件和 release.json。
5. 使用 `action=open` 和 root 重读当前生效版本。查看 branch 下 human/human-view.md，机器读取 source/source-case.v2.json 和 tests/test-data.json。修改业务时重新核对候选及新版评审。业务分支同级的用例 history 中保留旧资产及交接材料。发布中断后重试同一请求。
6. 同一用例改用新版数据时，用 test-case-authoring 的 revise 将已有 id 创建为新版草稿，替换数据和步骤中的相应取值。再次 begin_review，提供 revision_reason 记录改用该数据的依据。两次确认新版后发布。修改步骤来源、业务目标或规则需要更新相应录制候选。

## Validation

两端多步过程存在业务疑问时，一次集中澄清，在 compare 和 begin_review 中提交相同的 step_rules。例如 `{"finger":[{"step":1,"expected":"显示查询框","source":"模拟规则确认记录 Q1"}]}`。电脑端使用 computer 数组。逐条核对问题来源并填写预期，动作或原帧缺失时补录。选择转写返回的精确修订路径并保留原候选。发布会从两端原材料和记录的规则重新核验。

当自然语言规则描述业务效果时，可在每个来源的 step_rules 项中增加 `"signal":{"attribute":"text","data_ref":"试点数据"}`。data_ref 须为该步骤引用的已定稿测试数据名。精确常量可写为 `"signal":{"attribute":"checked","value":"true"}`。绑定沿用此条澄清的 source。两次评审均显示该属性、精确值或数据引用以及来源。手写用例的步骤可填写「读值绑定」，内容采用相同字段并增加 source。

若自由文本无法按原有发布规则取得预期，请在对应候选补充有来源的绑定，重新 begin_review，依次确认规则、全文并发布新版。四列全文保留原业务措辞，source-case 的步骤 binding_ref 记录属性，postconditions 的 expected_ref 指向同版参数或步骤精确预期。

使用已安装的 FFmpeg，运行 `python -m unittest discover -s tests -p test_handoff_entry.py`。用 open 重读已发布清单和文件摘要，核对版本、触点编号、分支数据及中文四列表格。

## Safety

模拟试点应指定隔离资产目录。缺少来源原件或同版确认时，恢复原件或请相应评审人重新确认。实机业务、真实评审和发布须遵循试点授权。
