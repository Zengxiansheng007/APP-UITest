# CR-20261202-018 · 键入取证与逐步业务澄清

| 项目 | 记录 |
|---|---|
| 基线 | fd538b9 |
| 作者 | Codex |
| 来源 | Android P0 v1.1 #5、#6、#7 的集成复审 |
| 变更位置 | SKILL.md 手机转写、规则澄清与定稿 |
| 影响 | core-skill-md、downstream-and-handoff |
| Status | validated |

## Summary

多步用例可引用原帧核对实际键入内容，逐步确认业务规则并交接定稿。

## Context And Problem

从同一段视频得到的中间步骤可能缺少业务预期，初版也无法表示键入字符。同一目录再次转写可能影响已发布的引用。

## Sections Changed

手机手录增加键入的独立前后帧、专用数据和单次字符说明。业务规则可记录来源和对应的可观测属性。

## Decision And Alternatives

把实际键入、输入后完整值及选中已有值分别保存。每个触点保留自己的编号和帧时刻，业务人员可以在同一轮集中答复各步的预期。

## Detailed Change

输入法提交或逐键输入需要可辨认的按键、输入框前帧和后帧。规则澄清写入当前对照版本，发布时再次核对来源。再次转写如改变材料会生成新的候选路径。业务预期的精确属性值可以引用定稿数据，在规则和全文中分别确认。

## Impact Analysis

旧交接按原路径和摘要重新打开。业务人员可以在新修订中更新规则，探索按所选版本读取对应控件属性。

## Validation Evidence

`python -m unittest discover -s tests -p test_clarified_pair.py` 验证公开数据的连续键入、整词提交、选行、多步双评审、发布和探索。更改读值属性或截短预期被拦截，旧版重开仍引用原候选。

## Safety And Privacy

使用虚构的 SIM-A001 和隔离模拟设备。口令、验证码和真实业务数据排除在公开样本之外。

## Risks And Follow-up

实际输入法、帧精度、目标机读值和业务人员确认留待现场验收。
