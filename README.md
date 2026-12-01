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

完整操作见[项目 Skill](.agents/skills/android-p0-workbench/SKILL.md)。每个试点使用独立目录，APK、截图、业务输入和评审数据库保存在本机。请保留整份试点目录以便从原始材料重开。单元测试在临时目录运行。

```powershell
python -m unittest discover -s tests -v
```

本项目代码使用 [MIT 许可证](LICENSE)。Python、Tcl/Tk、Android Platform-Tools、可选的 MCP 驱动及被测 APK 均由各自发布方提供。可在 IDE 中以模块 p0 启动调试，在设备观测、目标定位和当前值比较处设置断点。

## 连接探索 Agent

在工作台“真机探索”选定已交接的用例和版本。在支持 stdio 的 MCP 客户端将命令设为运行本项目的 Python，参数设为 `-m p0.explore_mcp --root <试点绝对目录>`，工作目录设为仓库根目录。先调用 context 核对版本与数据，确认现场后调用 prepare，再用 observe 读取本步页面。run_step 接收该步动作、定位、读值属性、预期与超时规则。动作前定位失败时，用 observe 重新观察并修正 run_step 的定位。动作已发送且断言待确认时，用 observe 检查现场，再用 resume 或工作台“仅复查当步断言”重读。原尝试保存在报告的 attempts 中。若设备未确认动作是否送达，请恢复约定起点后重新准备。

需要厂商建议时，工作台使用 P0_MODEL_ENDPOINT、P0_MODEL_NAME 和进程内的 P0_MODEL_KEY。使用本次实际授权的完整厂商地址、模型和输入。模型建议只能帮助决定下一步去哪里观察。固定脚本直接通过设备读取业务值。
