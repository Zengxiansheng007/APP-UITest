---
name: app-handoff
description: 对照同一 Android 试点的电脑操控和手机手录候选，将完成规则及全文评审的一条 P0 发布到指定业务分支，供工程师和脚本读取同版资产。
---

从安装本项目的目录运行 `python -m p0 invoke app-handoff --request request.json`。工作台的「候选对照与交接」使用同一入口。

1. 使用 `action=compare`，指定试点目录 `root`，以及 `computer_candidate`、`finger_candidate` 各自的 candidate.json。按 rows 核对操作、关键数据、预期，沿 traces 打开两份来源。原件缺失时回对应录制入口补录，预期不清时先澄清并更新转写。
2. 指定 `action=begin_review`，保留两份候选路径，填写 `selected`（computer 或 finger）及 `decisions`（步骤编号字符串到业务裁决理由的对象）。保留返回的 id、version。
3. 通过本项目 test-case-authoring 为这个 id 和 version 先 confirm_rules，再 confirm_full。模拟试点使用 simulated 确认，实机用 human 确认。
4. 提交 `action=publish`，带 root、id、version、branch。branch 是按顺序列出项目组、产品、系统、各层模块、功能的目录名数组。branch_id 默认为 main，正式 asset_root 默认为 D:/APP-UITest；模拟应明确填写隔离目录。发布程序生成分支目录、三份同版文件和 release.json。
5. 使用 `action=open` 和 root 重读当前生效版本。查看 branch 下 human/human-view.md，机器读取 source/source-case.v2.json 和 tests/test-data.json。修改业务时重新核对候选及新版评审。业务分支同级的用例 history 中保留旧资产及交接材料。发布中断后重试同一请求。
