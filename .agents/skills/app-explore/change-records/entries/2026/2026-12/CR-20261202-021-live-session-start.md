# CR-20261202-021 · 核验已建立的 Appium 会话起点

| Field | Value |
|---|---|
| Status | validated |
| Target Skill | app-explore |
| Change Type | fixed |
| Scope | core-skill-md, downstream-and-handoff |
| Source | Android 真机探索与起点复核冲突 |
| Baseline | f39d770，原 SKILL.md SHA-256 5571F543C1AE9041A79F759E02AE0AAED020BC4CA49A46F664FAC4B68E646C9C |
| Author | Codex |

## Summary

保留真实会话创建回执，使用同会话的设备信息和页面树核对起点。

## Context And Problem

UiAutomator2 已经注册 Android 的界面自动化服务。在同一设备再次启动独立的 `uiautomator dump` 会失败。

## Sections Changed

更新 SKILL.md 的 Android 逐步探索段落，说明 begin 的原始回执与后续调用。

## Decision And Alternatives

彼此关联的页面与设备回执用来核对会话；角色、测试数据、APK、前台和截图继续独立核验。

## Detailed Change

工程师可以沿用已建立的 Appium 会话开展探索并保留起点。随后的业务动作、读值及固定回放沿用原流程。

## Impact Analysis

影响 app-explore 的进入条件和交给固定脚本编写的真实探索证据。独立准备和模拟入口继续可用。

## Validation Evidence

真机探索 `910ccc901f554cfc8837510bf728b8c2` 从会话页面树核对起点，随后独立读出 focused=true 和草稿值 QW2026。修订后的设备身份检查在另一次会话 `d53e866c5e2c442abff59ff9a7788229` 单独验证。绑定设备写入的随机文件与 Appium 同会话读取内容摘要一致，入口清理测试文件后核对起点。错设备、旧调用令牌和恢复清理另用模拟回执验证。两个真机回执均保留在本次试点的 runs/h7574/explorations 中。项目本地 create-skill 的严格变更记录校验返回 validated-candidate，P0/P1/P2 均为零。

## Safety And Privacy

会话回执留在本地试点目录。这里的操作说明不含真实身份、凭据或私有业务页面。

## Risks And Follow-up

若无法用同一会话的原始证据核对目标，入口应停止并指出需要恢复的条件。
