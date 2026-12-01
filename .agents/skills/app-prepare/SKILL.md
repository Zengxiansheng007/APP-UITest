---
name: app-prepare
description: 为 Android P0 选定一台设备、一个 APK 和可恢复的核心业务起点，比较当前页面、角色与数据。Use when binding a pilot or checking the restored start before recording, exploration or replay.
---

# 核对 Android 试点起点

从项目根目录执行。一次试点的两种录制与两次回放共用同一 root。模拟与真机试点各用独立目录。

1. 模拟练习时，执行 `python -m examples.prepare_simulation runs/demo-sim`。它生成固定内容的 APK 替身、独立的设备观察样本及 UTF-8 请求文件。
2. 执行 `python -m p0 invoke app-prepare --request runs/demo-sim/prepare-request.json`。核对返回的 evidence_kind、status、differences 和 recovery。打开 root 下的 pilot.json 检查包版本、设备、APK 摘要及业务条件。
3. 把请求的 action 改为 recheck。将 observation.version 改为 2.0 或把 context.role 改成访客，再运行同一命令，核对差异中的预期与实际。恢复样本值后复核，ready 表示本次起点与绑定相符。模拟核对只为离线流程提供证据。
4. 已获现场授权时，使用单独的 root 和 evidence_kind=live。可以从工作台“试点与起点”选择真机及 APK，也可按示例构造 bind 请求。CLI 通过 ADB 读取绑定设备的实际包摘要、版本、Activity 及可见文字。context 中的 role、data、start_state 逐项填写工程师本次对照现场后的结果。缺项时核对结果会提示“未核对”。
5. 在 pilot.goal 写明只读路径代表的核心业务；若 mode 为 write，在 lookup 写明按哪个标识查回本次写入记录，在 recovery 中写明如何恢复数据与页面。按 recovery 恢复后用 recheck 再读现场。

## Validation

首次 bind 通过起点检查后保存绑定。已有目录接受相同绑定，另一业务或恢复办法请换用独立 root。有设备截图时，用返回的 attempt 定位 preparations/<attempt>/start.png，并与 observation.screenshot_sha256 核对。

项目根目录 LICENSE 是本项目的 MIT 许可证。设备采集与差异计算见 p0/device.py，入口见 p0/prepare_entry.py。可通过 IDE 在 run、observe 或 check_start 设置断点，从模块 p0 调试同一条命令。用 `python -m unittest discover -s tests -p test_prepare_entry.py -v` 复验离线请求。

## Safety

模拟试点使用独立目录与测试数据。真机路径核对所选设备编号、APK 和本次授权。
