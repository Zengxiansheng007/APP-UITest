---
name: app-record
description: 使用 APP 工作台记录绑定 Android 设备上的电脑操控或工程师明确要求的手机手录，收取同次录制原件、状态与可信区间。
---

# APP 操作录制

先用 app-prepare 绑定试点，确认已登录和专用测试数据。口令和验证码应在演示前输入。按工程师指定的模式运行 `python -m p0 invoke app-record --request request.json`，或在工作台「项目 Skill」调用同名入口。

电脑录制用 `mode=computer`、`action=record` 和已绑定试点的 root、evidence_kind。按顺序填写 events，点按使用 kind=tap 和整数 x、y，输入使用 kind=input 和 value，关键动作漏录时使用 kind=missing 和简要说明。模拟请求可用 `examples.computer_simulation.make_request(root)` 生成。真机交互可在工作台「电脑操控」选择开始录制、点击画面、停止并保存。用 `action=open`、同一 root、mode 和 recording 目录重开，再将该目录交给 test-case-authoring 的 Android/Appium 转写入口。

手机真机请求填写 `root`、`mode: finger`、`evidence_kind: live`、`manual_requested: true` 和目标内置触屏路径 `device_path`。使用试点同一设备的 `adb -s SERIAL shell getevent -lp` 确认直接触屏及两轴范围。需要可用的 adb 和 FFmpeg，可用请求字段 `ffmpeg` 指定解码器。该入口打开可见 Windows 终端。两路就绪后手动演示，一次 Ctrl+C 收尾；等终端列出结果，亦可查看返回的 result.json。权限不足、方向改变、断线或到限，查看 touch.json 里的 reason、valid_device_ms 与已有文件。另开新段保留原编号与两次录制之间的缺口。

模拟手录使用模拟试点，指定 `evidence_kind: simulated`，在 `simulation` 提供 `video`、`getevent` 文件路径、`start_device_ms`、`duration_ms`、`orientation`、`display_size`、`x_range`、`y_range`。返回 complete 时仅交同编号 MP4 和 touch.json 到 test-case-authoring。partial 时按缺项补录。模拟样本只证明软件行为。

