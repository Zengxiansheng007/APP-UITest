# Android P0 真机工作台

从一个 APK 和一台 Android 真机开始，两种录制分别产生一份中文候选，经业务规则和全文评审交接一条定稿。手写用例也可单独参加这两次评审。

## 启动

使用带 Tk 的 Python 3.11 或更新版本。把 Android SDK Platform-Tools 中的 adb 加入本次终端的 PATH，在手机上启用 USB 调试并授权电脑。从本仓库运行以下 PowerShell 命令。

```powershell
adb devices -l
python -m p0 --root runs/qwen
```

第一次进入“试点与起点”时填写设备、APK、包名、版本、角色、数据和恢复办法。对于已安装的单 APK 应用，可用 `adb -s <serial> shell pm path <package>` 找到 base.apk，再用 `adb -s <serial> pull <path> <本地文件.apk>` 取得同一份安装包。起点核对会比较已安装 APK 摘要和现场页面。业务角色及数据由测试人员核对。

可从“打开 Inspector / IDE”选择已安装的调试工具。固化前修改业务规则时，先保存交接用例的新修订，并在原录制入口更新转写。重新对照候选、完成两次评审并发布后，旧交接原文保存在试点的 `handoff-history` 目录。

完整操作见[项目 Skill](.agents/skills/app-uitest/SKILL.md)。在工作台的「项目 Skill」页选择承办入口，或运行 `python -m p0 list` 查看版本，再用 `python -m p0 invoke <入口名> --request <请求.json>` 办理。每个试点使用独立目录。正式分支保留发布清单、业务源用例、测试数据及中文四列表格，试点目录保存录制、评审历史及尝试原件。

手机手录还需要 FFmpeg。可将可执行文件的绝对路径放入当前进程的 `P0_FFMPEG`，或将 ffmpeg 加入 PATH。在「手机手点」页填写已核对的触屏节点并启动可见终端。两路均就绪后在手机上操作，最后在该终端按一次 Ctrl+C。用「打开双原件并转写」选择同次 MP4 和触点文件。已有静态画面录制仍可从历史入口重开。

## 无设备演练

以下命令使用虚构的订单、可播放的合成 MP4、触点轨迹和本地 Appium 回执。请给每次演练指定一个尚未创建的目录。在装有 FFmpeg 的 Windows 主机上运行：

```powershell
python -m examples.pilot_simulation runs/my-order --ffmpeg (Get-Command ffmpeg).Source --full
```

完成后打开该目录中的 `simulation-result.json`，其中列出了固化脚本与两次独立回放的离线 HTML。正向回放应读到 `SIM-A001`，错误预期对照应在同一步报告预期 `SIM-B999`、实测 `SIM-A001`。设备操作、厂商请求和评审人在此演练中均为模拟。逐票结果与延期验收见 [v1.1 模拟交付](docs/v1.1-simulation.md)。

只想从录制稿编写中文用例时，可把 [同次模拟 MP4 与触点文件](examples/fixtures/order-handset) 交给项目的 `app-uitest`，说明「把这两个文件转成功能测试用例」。命令行可传入下面的请求，`root` 用于保存生成的候选。如果 FFmpeg 不在 PATH 中，请先设置 `P0_FFMPEG`。

```json
{
  "intent": "将手机手录转为中文用例",
  "input": {
    "root": "runs/sample-author",
    "video": "examples/fixtures/order-handset/e085637eb6d34aa2b7e23696e3b69763.mp4",
    "touch": "examples/fixtures/order-handset/e085637eb6d34aa2b7e23696e3b69763.touch.json"
  }
}
```

将请求保存为 UTF-8 JSON，从仓库根目录执行 `python -m p0 invoke app-uitest --request 请求.json`。

```powershell
python -m unittest discover -s tests -v
```

本项目代码使用 [MIT 许可证](LICENSE)。Python、Tcl/Tk、Android Platform-Tools、可选的 MCP 驱动及被测 APK 均由各自发布方提供。可在 IDE 中以模块 p0 启动调试，在设备观测、目标定位和当前值比较处设置断点。

## 连接探索 Agent

在工作台「Appium 探索」页或通过 `app-explore` 选择已发布的用例。Codex 在 Appium MCP 会话上执行入口返回的具体工具调用，再把该调用的回执交还同一尝试。点击后等待读值时沿用原步骤。工具、参数和恢复规则见 [app-explore](.agents/skills/app-explore/SKILL.md)。

厂商建议按本次已授权的模型和测试内容请求。判断业务是否成功时，比较本次步骤原件的独立读值和定稿预期。固定脚本关闭模型回放。离线可分别调用 app-evidence 查原件、app-verify 复核某步、app-report 重建一次尝试的中文报告。
