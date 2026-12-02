# CR-20261202-020 · 手机输入功能视图

| Field | Value |
|---|---|
| Status | validated |
| Target Skill | test-case-authoring |
| Change Type | fixed |
| Scope | core-skill-md, downstream-and-handoff |
| Source | Android P0 v1.1 真机验收 |
| Baseline | c1f9066，原 SKILL.md SHA-256 CD5C0C02EDF22F6D630010C5B35DB8C0AC70B5942ADBD598BDB7B3DC6B8AC803 |
| Author | Codex |

## Summary

在一次转写内看帧、保留按键来源，并提供可读的功能步骤。

## Context And Problem

逐键证据适合回查，工程师还需要读到本次实际输入的完整内容。缺少发送动作的草稿录制应结束于输入检查点。

## Sections Changed

更新 SKILL.md 的手机手录段落，保留既有入口。

## Decision And Alternatives

复用同次原件和原有入口，异常记录留在各自的录制编号下。

## Detailed Change

在一次转写内看帧、保留按键来源，并提供可读的功能步骤。

## Impact Analysis

影响手机候选的功能视图和下游比对。历史材料保持原有来源。

## Validation Evidence

以「将本次手机手录转为功能测试用例」交给 app-uitest。仅给双原件时返回 118 张检查帧；Codex 核对后以同次观察取得三份分段候选。草稿候选保留十项触点动作，功能视图为两步。工作台和 app-handoff 均支持同一视图；规则与全文分别由业务方确认。

在项目目录运行 create-skill 的 `scripts/validate_create_skill.py .agents/skills/test-case-authoring --require-change-records`。本地校验返回 validated-candidate，P0/P1/P2 均为 0。前述公开入口的实际回执保存在试点 `runs/h7574/receipts` 下的 03-observed-result.json、04-compare-result.json、08-publish-result.json。技术核验仅覆盖本项目安装。敏感信息检查覆盖本次 Skill 变更；文档仅用公开专用测试编号。

## Safety And Privacy

以专用测试数据做本地验证。原件保留在项目试点目录内。

## Risks And Follow-up

真机、人工评审和已有离线样本的证据分别登记。
