---
name: app-ui-test
description: 从 Android 工作台或独立请求办理真机准备、录制转写、用例交接、Appium 探索、证据核验、固定回放及离线报告。Use for Android P0 workflows and reading previous APP-UITest pilot artifacts.
---

# APP-UI-TEST

执行按模块交付报告的 Android MCP 任务时，通过本入口指定 `entry=app-explore`。读取[任务创建、录屏、逐步取证与收尾](references/module-exploration.md)，选择已发布版本、已确认用例集或编写前目标。收尾返回的 `html` 是本次任务的模块报告。

在包含 `p0/` 的 APP 安装目录运行 `python -m p0 --root <试点目录>` 打开工作台。`python -m p0 list` 查看本端发布的承办入口和版本。单项调用使用 `python -m p0 invoke <完整入口名> --request <UTF-8请求.json>`，读取返回的入口、实际加载位置及结果。各项请求字段见该入口的 SKILL.md。

选择设备、APK 和起点用 app-prepare。明确要求开录或重开原件用 app-record。提供电脑录制或同次手机视频及触点要求中文用例时直接转 test-case-authoring。有 PRD 且要梳理测试范围时转 test-point-discovery。业务规则确认、全文确认均绑定同一版本。模拟答复保留模拟标识。

候选比较和唯一发布用 app-handoff。探索用 app-explore。按尝试找步骤原件用 app-evidence，复核预期与实测值用 app-verify，重建报告用 app-report。单项到返回结果为止。经工程复核的定稿交 app-script-build，app-replay 使用同一份脚本完成模型关闭的正向和错误预期对照。

## Validation

建立独立 APP 安装时从源码运行 `python -m p0.install --upstream <上游发布根> --dest <新的项目目录>`。上游目录须分别包含 test-case-authoring、test-grill-me、test-point-discovery、archify，本端同时锁定四份完整发布的文件摘要。进入新目录后运行 `python -m p0.install --diagnose .`，查看十个 APP 入口及两项通用能力的版本、实际加载路径与资源缺口。本端宿主发现根为新目录内的 .agents/skills，运行时从 private/upstream 读取通用包。录制和双评审的 Android 接口见安装下的 private/android-authoring.md。

PRD 梳理请求给出 intent=梳理测试点 和 input.prd（UTF-8 文件路径），先读取返回的锁定版阶段说明，再按其要求澄清和确认大纲。写待评稿时追加 review_request（上游 review_bundle 的 JSON 输入文件）和 output（尚未创建的目录）。上游校验大纲及每项规则的证据后返回 points、人工稿与 Agent 入口。

核对发布版本、试点根、证据来源、尝试编号及返回结果。模拟验收、人工评审、真机观察分别记录。

隔离安装试验从项目源码运行 `python -m p0.lifecycle <隔离主机根> app seed <独立APP安装目录>`。已具备 Web 安装时将平台改为 `web` 并指定含 `skills/` 的独立 Web 安装目录。记录返回的 revision。业务目录使用安装副本外的绝对路径。继续使用同一命令前缀 `python -m p0.lifecycle <隔离主机根> app`，按需追加 `run <入口> --request <绝对路径>`、`upgrade <子入口> <新包> <版本>`、`history`、`rollback <修订编号>` 或 `uninstall`。总入口发起的探索或评审从同一试点根续接启动修订。

## Safety

手机手录等待明确启动要求。使用已登录状态及专用数据。模型探索按本次厂商和数据授权处理，固定回放关闭模型。
