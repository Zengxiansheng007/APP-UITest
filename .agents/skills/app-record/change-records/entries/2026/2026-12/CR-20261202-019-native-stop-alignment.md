# CR-20261202-019 · 原生录制收尾和对齐

| Field | Value |
|---|---|
| Status | validated |
| Target Skill | app-record |
| Change Type | fixed |
| Scope | core-skill-md, downstream-and-handoff |
| Source | Android P0 v1.1 真机验收 |
| Baseline | c1f9066，原 SKILL.md SHA-256 3859124BA01C417E285521A9CDB7F294C8CB46AD9BACE281CF518390C2AFA50A |
| Author | Codex |

## Summary

保存录制终端回执、复核同段时钟证据并处理未完整收件。

## Context And Problem

可播放的视频与同目录的被动触点日志可能先于最终回执落盘。带界面副作用的点也会使首尾拟合失去验收意义。

## Sections Changed

更新 SKILL.md 的 Validation段落，保留既有入口。

## Decision And Alternatives

复用同次原件和原有入口，异常记录留在各自的录制编号下。

## Detailed Change

保存录制终端回执、复核同段时钟证据并处理未完整收件。

## Impact Analysis

影响手录到对齐和手势识别的交接。历史材料保持原有来源。

## Validation Evidence

以「核对这段手录的触点和长按菜单」从公开 app-record 发起核验，20 个观察点全部命中控件，最坏误差 82–95 ms，菜单出现的帧和双指轨迹均可回查。另以无时钟桥、越界帧号、换段缺轨和 Windows 重复 Ctrl+C 作反向检查。

在项目目录运行 create-skill 的 `scripts/validate_create_skill.py .agents/skills/app-record --require-change-records`。本地校验返回 validated-candidate，P0/P1/P2 均为 0。前述公开入口的实际回执保存在试点 `runs/h7574/receipts` 下的 02-gestures-result.json。技术核验仅覆盖本项目安装。敏感信息检查覆盖本次 Skill 变更；文档仅用公开专用测试编号。

## Safety And Privacy

以专用测试数据做本地验证。原件保留在项目试点目录内。

## Risks And Follow-up

真机、人工评审和已有离线样本的证据分别登记。
