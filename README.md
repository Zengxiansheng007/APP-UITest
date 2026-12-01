# Android P0 真机工作台

从一个 APK 和一台 Android 真机开始，两种录制各地产生一份中文候选，经业务规则和全文评审交接一条定稿。手写用例也可单独参加这两次评审。

## 启动

使用带 Tk 的 Python 3.11 或更新版本。把 Android SDK Platform-Tools 中的 adb 加入本次终端的 PATH，在手机上启用 USB 调试并授权电脑。从本仓库运行以下 PowerShell 命令。

```powershell
adb devices -l
python -m p0 --root runs/qwen
```

第一次进入“试点与起点”时填写设备、APK、包名、版本、角色、数据和恢复办法。对于已安装的单 APK 应用，可用 `adb -s <serial> shell pm path <package>` 找到 base.apk，再用 `adb -s <serial> pull <path> <本地文件.apk>` 取得同一份安装包。起点核对会比较已安装 APK 摘要和现场页面。业务角色及数据由测试人员核对。

完整操作见[项目 Skill](.agents/skills/android-p0-workbench/SKILL.md)。每个试点使用独立目录，APK、截图、业务输入和评审数据库保存在本机。请保留整份试点目录以便从原始材料重开。单元测试在临时目录运行。

```powershell
python -m unittest discover -s tests -v
```

本项目代码使用 [MIT 许可证](LICENSE)。Python、Tcl/Tk、Android Platform-Tools、可选的 MCP 驱动及被测 APK 均由各自发布方提供。可在 IDE 中以模块 p0 启动调试，在设备观测、目标定位和当前值比较处设置断点。
