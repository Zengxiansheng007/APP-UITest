---
name: app-record
description: 使用 APP 工作台记录绑定 Android 设备上的电脑操控或工程师明确要求的手机手录，收取同次视频与触点。Use when recording, reopening, aligning or inspecting Android P0 manual actions.
---

# APP 操作录制

## Safety

先核对串号、角色和数据范围。手机上“显示点按操作”原先关闭时，须在本段请求指明 `allow_temporary_show_touches: true` 才会临时开启；收尾回读原值。断线时根据收尾结果给出的原设备恢复命令处理。

## Validation

检查模拟或现场证据类型、两路就绪、末帧与末次实际抬起。另开段时可传同一试点的 `previous_touch`，新原件记录可信区间之间的间隔。

先用 app-prepare 绑定试点，确认已登录和专用测试数据。口令和验证码应在演示前输入。按工程师指定的模式运行 `python -m p0 invoke app-record --request request.json`，或在工作台「项目 Skill」调用同名入口。

电脑录制用 `mode=computer`、`action=record` 和已绑定试点的 root、evidence_kind。按顺序填写 events，点按使用 kind=tap 和整数 x、y，输入使用 kind=input 和 value，关键动作漏录时使用 kind=missing 和简要说明。模拟请求可用 `examples.computer_simulation.make_request(root)` 生成。真机交互可在工作台「电脑操控」选择开始录制、点击画面、停止并保存。用 `action=open`、同一 root、mode 和 recording 目录重开，再将该目录交给 test-case-authoring 的 Android/Appium 转写入口。

手机真机请求填写 `root`、`mode: finger`、`evidence_kind: live`、`manual_requested: true` 和目标内置触屏路径 `device_path`。使用试点同一设备的 `adb -s SERIAL shell getevent -lp` 确认直接触屏及两轴范围。需要可用的 adb 和 FFmpeg，可用请求字段 `ffmpeg` 指定解码器。该入口打开可见 Windows 终端。两路就绪后手动演示，一次 Ctrl+C 收尾；等终端列出结果，亦可查看返回的 result.json。权限不足、方向改变、断线或到限，查看 touch.json 里的 reason、valid_device_ms 与已有文件。另开新段保留原编号与两次录制之间的缺口。

模拟手录使用模拟试点，指定 `evidence_kind: simulated`，在 `simulation` 提供 `video`、`getevent` 文件路径、`start_device_ms`、`duration_ms`、`orientation`、`display_size`、`x_range`、`y_range`。返回 complete 时仅交同编号 MP4 和 touch.json 到 test-case-authoring。partial 时按缺项补录。模拟样本只证明软件行为。

核对落点时，以同一公开入口提交 `{"action":"align","video":"同编号.mp4","touch":"同编号.touch.json"}`。读取 `checks` 中每个事件的 `frame`（从 0 起）、`mapped_ms`、`observed_ms`、`error_ms`、`control` 和 `bounds`（右、下边界不含）。仅在 `verified` 为真时采用本次抽查结果，业务步骤排除 `calibration_ids`。模拟样本自动解码逐帧红点，控件名称来自经画面边框核对的模拟布局。

一般视频先从同次 MP4 逐帧观察触点，记录独立观察 `observations`。每项给出 `event_id`、实际看见触点的 `frame`、画面像素 `observed_xy`、控件名称 `control` 和该帧的控件矩形 `bounds`。从触点映射时刻推算的帧不作独立观察。设备时钟需要校准时另填首尾两项 `anchors`，每项给出无副作用的手点编号和独立观察到的帧号。失败或画面无法辨认时，保留原件和缺项。

查看手势时，把同一请求的 `action` 改成 `gestures`。按返回顺序核对 `gestures` 中的触点编号、`video_interval_ms`、控件与轨迹。单指离起点超过有效视频短边的 3%（至少 2 像素）记为滑动；其余按设备时钟区分点击与持续至少 500 毫秒的长按。多指重叠整段保留各指轨迹，标为待核。若从原片看见页面反应，可在对应独立观察内填入 `reaction` 对象的 `frame` 与 `text`。核对帧须处于该动作可观察的时段，未观察的反应留空。

