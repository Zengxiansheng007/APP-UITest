---
name: app-report
description: 重建或查看指定 Android P0 尝试的中文离线报告。Use for app-report, replay report reconstruction, or reviewing original step evidence without a device.
---

在项目工作台选择 `app-report`，或在项目根目录执行 `python -m p0 invoke app-report --request request.json`。请求使用 UTF-8。

```json
{"root":"runs/demo","kind":"replay","attempt":"demo-run","review_id":"case-01","version":1}
```

1. 选择已有尝试。回放使用 `replay`，探索使用 `exploration`。向工程师核实缺失的身份信息。
2. 打开返回的 `result.html`。默认保存在运行根目录的 `rebuilt-reports`，也可用 `output` 指定原件目录以外的新 HTML 路径。保留运行目录以供点击打开本次步骤的现场。
3. 核对绑定 APK、设备、用例与脚本版本。阅读每步评审预期、本次预期、独立实际值与判定。错误预期对照须使用对应回放尝试。缺少独立读值时查看待核原因。报告沿用本次记录中的身份，模拟样本只支持模拟结论。

## Validation

执行 `python -B -m unittest discover -s tests -p test_report_entry.py`。检查正反报告、跨尝试引用、现场缺项，以及重建前后尝试数量和原件内容。

## Safety

仅使用本地 Python 和已保存的尝试文件。若入口返回 `invalid`，按原因核对请求或选择新的输出路径。交付报告前核实原件中的业务数据和接收方权限。
