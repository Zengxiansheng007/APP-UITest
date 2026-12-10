---
name: app-report
description: 生成和重建 Android 探索或回放的模块 HTML，按用例、步骤和尝试核查现场，按需导出可独立阅读的单文件。Use for Android exploration and replay reports, rebuilding interrupted tasks and portable offline HTML.
---

从项目工作台选择 `app-report`，或执行 `python -m p0 invoke app-report --request request.json`。请求使用 UTF-8。

1. 已有任务提供 `{"root":"runs/demo","task_id":"station-01"}`。入口按采集清单中的产品目录与主测模块归档。确认缺失的归属信息。
2. 直接归档已保存的探索或回放时，提供 `root`、`product_dir`（绝对路径）、`module`、`task_id` 和 `attempts`。每次尝试包括 `kind`（`exploration` 或 `replay`）、`attempt`、`review_id`、`version`。单条尝试也可直接提供这四个字段。历史单尝试重建仍支持原有输入及显式 `output`。
3. 打开返回的 `result.html`，按下方“模块报告版式”核对各用例。归档报告使用同目录下的 `assets`，原件链接指向本次取证位置。
4. 需要交付一个文件时，另行调用 `{"action":"export","archive_html":"<模块归档 HTML>","output":"<新的单文件 HTML>"}`，只复制返回的 HTML。单文件包含所用截图，完整录像、控件树与回执在原归档位置核对。
5. 中断时先核对最后位置与原因。交付失败时修复返回的输出问题，通过同一任务编号重建。运行中可先重建预览；后续收尾沿同一路径原子更新。报告标明模拟证据及逐次观察时刻，显示可核对的原片 PTS、任务墙钟覆盖或对应缺项。

## 模块报告版式

- 默认在一个页面按任务顺序展示全部用例。顶部目录支持按编号、名称、版本和执行结论筛选，点击目录项直达用例。每例提供返回目录的链接。
- 用例标题允许使用中英文标点，条件和结果之间可用逗号断句。目录、正文标题和标题搜索使用同一份标题文本，保留已确认的标点。例如“从已投放市切到未投放市后，展示兜底且不沿用起始市专属内容”。
- 每例先展示执行结论、判定依据和可用的代表截图，有关联录像时在归档中提供入口。下方证据矩阵按步骤并列展示操作、预期、现场读值、完整缩略图和采集明细。
- 结论配图与矩阵缩略图均按原比例显示整张画面，点击可放大。选择“查看详情”进入本例对应步骤，核对各次采集、原件、筛选理由和缺项。单文件离线版沿用同一版式。

## Safety

仅在本机读取已登记的任务原件。涉及真实业务数据时核实接收方权限；交付前查看单文件将包含哪些截图。

## Validation

运行 `python -B -m unittest discover -s tests -p test_module_report.py -v`，检查模块归档、不同尝试的读数和复制到空目录的离线文件。浏览器交互检查使用本机 Playwright 与 Chromium。历史入口回归运行 `python -B -m unittest discover -s tests -p test_report_entry.py`。
